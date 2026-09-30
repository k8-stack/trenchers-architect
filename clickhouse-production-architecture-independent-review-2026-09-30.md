# ClickHouse Production Architecture — Independent Review

**Date:** 2026-09-30 (measurements 14:00-16:30 UTC and 19:30-21:00 UTC). **Reviewer role:** independent principal ClickHouse / database performance / distributed-systems / blockchain-data architect. **Status:** REVIEW of `architect/clickhouse-production-architecture-2026-09-30.md` (PROP) and its companion audit `architect/clickhouse-deep-audit-and-redesign-2026-09-30.md` (AUD); the original documents are untouched. **Evidence:** `architect/evidence/clickhouse-2026-09-30-independent/` (storage-and-data.md, query-forensics.md, correctness.md, code-trace.md, sections/, infra.md, benchmarks-ft1.md), every number with its SQL/PromQL/command and window. **Code:** `solana-terminal` `origin/main` = `99a7270df`.

Verdict in one line: **the proposal is directionally right (mint-first key, versioned rows, rollups first, idempotent inserts, no mutations, backups first) and several of its structural pieces should change: keep one month-partitioned table on local disk instead of a hot/cold pair on Blob, gate writes on Confirmed slots instead of judging forks afterwards, stop the candle chain at 1 m, drop one rollup MV and the hash partition, and restate the part-count targets by arithmetic.**

## 1. Executive Summary

**What the production system is.** One ClickHouse 24.8.14.39 node (E4ps_v6, 4 vCPU / 32 GB, Premium SSD P20 512 GiB at 50 %, Azure Blob cold tier 176 GiB) holding 1.76 B trade rows (283 GiB, 49 % on Blob) and 81 objects in `pulse`/`ops`; one writer (st-indexerd) at 17-38 k trade inserts/day; 1.47 M SELECTs/day reading 51-67 TB for 147 M result rows (4,547 rows read per row returned), plus 2,917 SELECTs/day killed after reading another 15.7 TB; no replica, no Keeper, no backup.

**What is measurably wrong, in order of cost.**

1. `pulse.trades` is sorted `(slot, signature, event_index)` while **94.8 % of its calls and 98.8 % of its bytes (57.3 TB/day) filter by mint**. A single-mint read costs whatever the bloom filter admits: 270 parts / 43 M rows for a 1,096-row mint; the fully bounded counter rebuild still reads 8.7 M rows per call and is killed 12.5 % of the time at 280 parts per killed call. 70 % of mint-filtered bytes are already bounded, so bounding is not the lever; the key is. (§7, §13)
2. **`signature` is 50.6 % of the table at compression 1.02 and `trader` 19.3 % at 1.35**, with no codec; the same base58 columns are 56-77 % of `transfers`, `holder_state`, `trader_pnl_daily` and `mint_daily`. (§11)
3. **The cold tier is a dust engine**: 1,067 of 1,365 trades Blob parts are under 10 MiB, three partitions hold 27 % of all Blob parts (321, 293, 291 parts), `prefer_not_to_merge` freezes them, 384 history-walk day partitions hold 141 k rows, 11 partitions straddle both disks, the 45 GiB cache admits ~22 GB in 7 days because the lane that reads Blob bypasses it, and Blob returned NetworkError on 3.09 % of 51 M requests in 30 days. 75.6 % of Blob egress belongs to queries that were then killed. (§11)
4. **Part churn**: every trades flush writes six parts (trades + 5 sequential MV folds); ~20 small tables flush every 5 s; single-partition state tables are rewritten 190-730x per day; `watermark` (6 rows) receives 16.5 k inserts/day. Steady state ~300 k new parts/day and ~150 GB of merge writes; a cadence regression to ~1 s from 09-26 13:00 to 09-29 21:00 UTC pushed that to 702 k / 426 GB with no alert. (§14)
5. **Mutations as a work queue and as a repair tool**: ~6,700 `ALTER UPDATE`/day on a 7 MiB table (142 k part visits/day, 98 % untouched, 1,170 inactive parts); lightweight deletes on candles (0-748/day at 3.5-10 s each, 700 k part visits/week); `candles_1m` re-seeded from Blob-resident raw trades (488 + 810 GB read on the two 95-107 TB days). (§14, §20)
6. **Point lookups pay parts x granularity**: 1.02 M calls/day (69 % of all SELECTs) on `coverage`, `creates`, `holder_book_meta`, `graduations`, `mint_daily`, `token_card` read 8.5-157 k rows each to return 0.08-1 row. (§7)
7. **Rows that should never reach the serving table do, and rows that should are dropped**: 79-131 fork re-lands/day are kept (the writer keeps the fork copy and the confirmed copy lands ~1.5 h later), 3,763 phantom slots are open since 09-10 and none has ever been closed, ~3,000 rows/day are silently dropped on key collisions, the writer dropped 5.70 M rows in 7 days when its 100 k channel filled, and the channel is abandoned on stop. The indexer never receives slot-status frames (no `slots` filter). (§8, §19)
8. **The derived layer is arithmetically correct and institutionally distrusted**: `candles_1m` matches `candles_1s` on 9,724/9,724 buckets, `mint_daily` matches raw on 15/15 mints x 10 fields, `trader_pnl_daily` is bit-exact; yet 42 % of rollup answers in 7 days were refused by the gate and fell back to raw, no candle day since 08-26 is "trusted", 13,078 candle repairs are queued and 99 % never attempted. What is wrong in history is formula versioning (eight in-place `MODIFY QUERY` since 0009; OHLC of buckets folded before 09-29 18:00 differ by 0.002-0.5 %). (§10, §19)
9. **Operational exposure**: no backups (RPO 65 days hot, none for Blob), one plaintext user on the `default` profile for every service, lanes emulated per query, 100 % of reads anonymous (no `log_comment`), `MemoryTracking` peaks at 95 % of the 20 GB cap, the disk runs at 65 % avg / 87 % p95 busy with 42 % of samples above its 150 MB/s cap (served by the host cache), the pod cannot be moved (PDB, 8 cordons in 10 days, `provisioningState: Failed`). (§3, §21)
10. **Broken callers hidden in the error counters**: a `mint IN (...)` walker step fails 100 % with Code 164 since 09-29 18:00 (7,236 calls in 20 h); ~257 inserts/day fail before registration with `CANNOT_PARSE_INPUT`; two families return zero rows for 1.4 G rows read/day. (§7)

**What the proposal gets right (§23, 17 items):** the key, the version column, rollups first, tokens + MV dedup, the flush contract, no mutations, small-table tuning, the two projections, lane users, backups first, partition-swap repair, month partitions for cold, replica-as-availability, shard-by-chain, the observability contract.

**Where this review disagrees (§24, 13 items).** The hot/cold Blob pair with a `Merge` view and a nightly copy (D1) and day partitions on the hot table (D2) are replaced by one month-partitioned table on local disk: on a mint-first key the read floor is one granule per part touched (measured 0.35 ms/part, 1,569 parts for one 54-day mint on prod's own mint-first `transfers`; on ft-1 the same data costs 155,648 rows / 19 parts with day partitions and 8,192 rows / 1 part with month partitions, §13.4), so partition count is the lever, and Blob's measured benefit ($3/month) does not pay for its measured failure modes; the `Merge` view itself was measured to lose read-in-order and cross-member `FINAL`/tombstone semantics (T3). The 1 s → 1 m → 5 m → 15 m → 1 h MV chain (D3) stops at 1 m with a scheduled 1 h rung, because the chain's part fan-out (three more parts per flush) is what makes PROP's "< 60 k parts/day" target unreachable (D4: its own fan-out is ≈ 155 k/day at 5 s). Forks are gated at ingest on the stream's Confirmed slot status (D5) instead of judged and tombstoned afterwards, because the after-the-fact loop has never closed on this system. `holder_state` is not hash-partitioned (D6: ~560 k parts/day), `mint_price_summary` is folded into `mint_daily` (D7), FixedString re-encoding is deferred (D8), bounding is not a phase-1 lever (D9), the latency plateau was a query-text swap (D10), the gate machinery is retired rather than kept (D11), and the replica trigger is the first successful restore, not a product event (D12).

**Target (§26-37).** Option B: one writer, one node on local Premium SSD (P30 now, 2 TiB by month 9-12), `pulse.trades` month-partitioned mint-first `ReplacingMergeTree(ingest_version, is_deleted)` with 13-month TTL and a Parquet archive, `trades_recent` for slot-window readers, four MV targets (1 s candles → chained 1 m, `mint_daily` lifetime, `trader_pnl_daily` + trader projection, `trades_recent`), a scheduled 1 h candle rung, state tables at granularity 512/1,024 with ≤ 3 parts, a slot ledger fed by the stream, partition-swap repair with versioned formulas, three lane users, backups then Keeper + replica, one database per chain later.

**Expected, measured-basis outcome (§41):** reads 51-67 TB/day → < 6 TB; single-mint reads 8.7-20 M → ≤ 0.12 M rows; kills ~2,100/day → < 10; SELECT p95 129 → < 40 ms; 1 m chart 664 k → ~1-2 k rows; parts/day ~300-700 k → ~200 k; mutations → 0; Blob GETs 1.72 M/day → 0 from serving; phantom rows → ~0; writer drops → 0; RPO 65 d → 24 h. Cost ≈ $380 → ≈ $410/month now, ≈ $470 at 2 TiB, +$331 for the replica (§39).

**Migration (§40):** seven phases; the only user-visible step is a ≤ 2 minute writer pause after a 6-8 hour online copy; every phase has a flag or rename rollback; backups and a restore drill gate everything.

---
## 2. Scope and Methodology

**What was reviewed.** The production ClickHouse server `clickhouse-0` (namespace `trenchers`, cluster `franktrench-production`), every table in the `pulse` and `ops` databases, the `system.*` logs, the st-indexerd write path and the st-api / st-indexer / st-ai read paths at `solana-terminal` `origin/main` = `99a7270df`, the Kubernetes and Azure configuration, and the proposal `architect/clickhouse-production-architecture-2026-09-30.md` (PROP) with its companion audit `architect/clickhouse-deep-audit-and-redesign-2026-09-30.md` (AUD).

**How.** Five parallel evidence streams, all re-measured, none copied from AUD:

| Stream | Source | Evidence file (all under `architect/evidence/clickhouse-2026-09-30-independent/`) |
|---|---|---|
| Storage and data shape | `system.tables/parts/parts_columns/columns/data_skipping_indices/detached_parts/part_log/mutations/merges/settings/server_settings/disks/storage_policies/asynchronous_metrics/metrics/events/errors`, bounded row-level reads of `pulse.*` | `storage-and-data.md` |
| Query workload | `system.query_log` (spans 2026-09-24 00:00 to 2026-09-30 14:00 UTC, 24.35 M rows), `system.query_views_log`, `ops.ch_*` rollups | `query-forensics.md` |
| Data correctness | derived tables cross-checked against bounded raw recomputation with the exact MV bodies | `correctness.md` |
| Code trace | repository at `99a7270df`, prod manifests, migrations | `code-trace.md`, `sections/*.md` |
| Infrastructure | Prometheus (node exporter, cAdvisor, ClickHouse exporter, st-indexer metrics), Azure CLI, Azure Monitor, Azure Retail Prices | `infra.md` |

**Windows.** "24 h" is `2026-09-29 14:00` to `2026-09-30 14:00` UTC; "7 d" is `event_date >= 2026-09-24` (6.6 days, the whole retained `query_log`); "since start" is the 35.3 days since the 2026-08-26 03:06 UTC restart (`system.events`).

**Access limits (stated, not hidden).** Reads went through the ops MCP proxy as ClickHouse user `ops_mcp_ro` (`readonly = 2`, `default` profile, proxy deadline 30 s, 500-row cap). That user can see databases `ops`, `pulse`, `system` only; a database `wt` that st-api reads (`wt.token_identity`, `wt.fills`) exists on the server (it appears in `query_log`) but its DDL and sizes are **UNKNOWN** to this review. `kubectl exec` into prod and reading of credential files were not permitted to this session, so pod-level facts come from the manifests, Prometheus and the MCP `k8s_*` tools. No benchmark cluster was reachable in this session (see §41 for what must be run before cutover). Every number in this document carries its source; anything not measured is marked **UNKNOWN**.

**Conventions.** Sizes from `system.parts` are `bytes_on_disk` unless stated. Section numbering follows the required structure; §33 (ingestion) precedes §34 (repair). Bytes from `query_log` are ClickHouse's `read_bytes` (uncompressed as counted by the reader), decimal TB, with TiB in parentheses where AUD's number is compared. "Family" = `normalized_query_hash`. "Lane" is derived from the per-query `priority` setting (10 = background = `st_background` shape, 1 = interactive, none = unlaned) because **no SELECT on prod carries a `log_comment`** (1,473,863 of 1,473,863 finished SELECTs in 24 h have an empty one, `query-forensics.md` §1.4).

---

## 3. Production Environment

| Item | Measured | Source |
|---|---|---|
| ClickHouse | 24.8.14.39, uptime 35.29 d (since 2026-08-26 03:06 UTC), host `clickhouse-0` | `system.build_options`/`uptime()` (`storage-and-data.md` §1.1) |
| Topology | 1 node, 1 shard, 1 replica; `system.replicas` 0 rows; 0 `Replicated*`/`Distributed` tables; 0 Keeper sessions (`ZooKeeperSession = 0`); no `system.macros` | §1.4 |
| Users | `trenchers` (plaintext password, `::/0`, `default` profile, used by every service) and `ops_mcp_ro`; `st_interactive`/`st_background` profiles exist but **no user is bound to them** | §1.6 |
| Memory | `max_server_memory_usage` 20 GB (18.63 GiB); `MemoryResident` 5.44 GiB; OS cached 21.96 GiB of 31.28 GiB; `MemoryTracking` 5.33 GiB at sample | §1.2, §1.3, §1.7 |
| Caches | mark cache 2 GiB **100.0 % full, 7,066,250 files**, hit 99.77 %; index-mark cache 537 MB / 2.39 M files; uncompressed cache 8 GiB configured, 0 B used (`use_uncompressed_cache = 0`); filesystem (Blob) cache 45 GiB, 44.97 GiB used (99.9 %), 13,695 files, `cache_on_write_operations = 1` | §1.3, §1.4 |
| Pools | `BackgroundMergesAndMutationsPoolSize` **64** live (server_settings reports pool 16 x ratio 2 = 32; the live value is 2x that, source of the override UNKNOWN from SQL); move pool 16; common pool 16 | §1.7 |
| Concurrency | `max_concurrent_queries` 1000; per-user 56 (default), 24 (interactive), 4 (background); `max_connections` 4096 | §1.2, §1.6 |
| Local disk | `default`, 503.65 GiB, 252.24 GiB used (50.1 %), 251.4 GiB free | §1.3 |
| Object storage | disk `blob` (Azure) with cache wrapper `blob_cached`; policy `hot_cold` = volume `default` (move_factor 0.1) then volume `cold` = `[blob]` with `prefer_not_to_merge = 1`, `perform_ttl_move_on_insert = 0`. Only `trades`, `transfers`, `wallet_transfers` use it | §1.4, §2.1 |
| Parts | `TotalPartsOfMergeTreeTables` 7,067; `PartsActive` 7,225; `PartsOutdated` 4,757; `MaxPartCountForPartition` **320**; 1,144 detached `broken-on-start` directories (0 bytes, 2026-06-13..15 restore incident) | §1.3, §1.7, §2.4 |
| system logs | 11.58 GiB: `query_log` 6.95 GiB / 7 d, `processors_profile_log` 2.88 GiB / 3 d (152 M rows), `part_log` 1.07 GiB / 7 d, `trace_log` 468 MiB | §1.9 |
| Key per-query settings on the app user | `cancel_http_readonly_queries_on_client_close` **0** (server default; st-indexer sends it =1 per query, st-api never), `deduplicate_blocks_in_dependent_materialized_views` **0**, `parallel_view_processing` 0, `max_rows_to_read`/`max_bytes_to_read` 0 on `default` | §1.5 |
| Node / disk / Blob / cost / backups | see §11 (Storage), §39 (Cost) and `infra.md` | |

Errors since the restart (`system.errors`, §1.8): TIMEOUT_EXCEEDED 73,420; TOO_MANY_BYTES 23,676; TOO_MANY_ROWS 18,231; **CANNOT_PARSE_INPUT_ASSERTION_FAILED 9,073 (still occurring, ~257/day)**; READONLY 8,517; SOCKET_TIMEOUT 7,122; SETTING_CONSTRAINT_VIOLATION 6,353; NETWORK_ERROR 5,429; MEMORY_LIMIT_EXCEEDED 3,087; TOO_MANY_SIMULTANEOUS_QUERIES 7.

---

## 4. Current ClickHouse Architecture

```
Solana ──LaserStream gRPC (Processed; NO slots filter, so no slot-status frames)──▶ st-indexerd (1 pod)
   decoder ─▶ handlers ─▶ WriterEvent ─▶ mpsc channel ─▶ single writer task ─▶ HTTP :8123 (user trenchers, clickhouse-rs 0.13.3)
                                                             │ live lane: 5 s / 5,000-row batches; old-partition lanes; ~20 small-table inserters at 5 s
                                                             ▼
   pulse.trades  RMT(block_time)  PARTITION day  ORDER BY (slot, signature, event_index)  TTL 60 d → volume cold (Blob)
      ├─ MV mint_daily_mv       ─▶ mint_daily        (AMT, month, (mint, day), no TTL)
      ├─ MV candles_1s_mv       ─▶ candles_1s        (AMT, day, (mint, ts), 30 d)
      │       ├─ MV candles_1m_mv          ─▶ candles_1m         (AMT, day, (mint, ts), 365 d)      ← CHAINED from candles_1s
      │       └─ MV mint_price_summary_mv  ─▶ mint_price_summary (AMT, tuple(), mint)             ← CHAINED from candles_1s
      └─ MV trader_pnl_daily_mv ─▶ trader_pnl_daily  (AMT, month, (mint, trader, day), 90 d)
   pulse.transfers RMT  day  ORDER BY (mint, slot, signature, event_index)  TTL 30 d → cold
   holder_state RMT(ver) (mint, owner) no partition no TTL; ~30 state/ledger tables RMT; quarantine tables; ops.* hourly rollups
   readers: st-indexerd (background + interactive lanes, ~91 % of bytes), st-api (unlaned, raw reqwest), st-ai, ops MCP
```

Two facts here differ from AUD/PROP and matter for the redesign:

1. **The candle chain already exists.** `candles_1m_mv` and `mint_price_summary_mv` read from `candles_1s`, not from `trades` (`system.tables.dependencies_table`, `storage-and-data.md` §2.1; migration `0015_candles_1m.sql:55-82`). AUD §D.1 and §K describe "two independent MVs off raw trades" and PROP §4.5 introduces the 1s→1m chain as a new design. It is the current design. Each trades insert fans out to **5 MV inserts executed sequentially** (`parallel_view_processing = 0`): trades → mint_daily, candles_1s, trader_pnl_daily; then candles_1s → candles_1m, mint_price_summary.
2. **There is no `lane` column and no `log_comment` on reads.** Lanes exist only as per-query `priority`/`max_threads` settings set by st-indexer; st-api sets none.

Everything else in AUD §B is confirmed: slot-first key on trades, `prefer_not_to_merge` on cold, no Keeper, no backups, profiles unbound.

---

## 5. Actual Production Data Model

Full inventory (81 objects: 56 `pulse` + 8 `ops` MergeTree tables, 7 MVs, 2 Null tables, 8 views) with engine, partition, key, TTL and settings is in `storage-and-data.md` §2.1; the complete CREATE statements of the 12 core tables and all 7 MV bodies are in §2.5. The tables that decide the architecture:

| Table | Engine / partition / key / TTL | Rows | On disk | Parts (default / blob) | Partitions | Notes |
|---|---|---|---|---|---|---|
| `trades` | RMT(block_time) / day / (slot, signature, event_index) / 60 d → cold | 1,758.7 M | **283.36 GiB** (144.92 local, 138.44 Blob = 48.9 %) | 305 / **1,365** | 56 / **451** | 45 columns; only `block_time` has a codec; no `lane` column; 1,045 of the 1,365 Blob parts are Compact (tiny); oldest Blob partition 20240820 |
| `transfers` | RMT(block_time) / day / (mint, slot, signature, event_index) / 30 d → cold | 388.2 M | 38.75 GiB (1.37 local, 37.38 Blob) | 92 / **1,936** | 30 / **859** | already mint-first: the live specimen of PROP's hot-table read floor (§13) |
| `candles_1s` | AMT / day / (mint, ts) / 30 d | 193.2 M | 12.91 GiB | 167 | 32 | fed by `candles_1s_mv` from trades |
| `candles_1m` | AMT / day / (mint, ts) / 365 d | 69.6 M | 4.74 GiB | **629** | **366** | fed from `candles_1s` (chain) and from `candles_1m_backfill_null` (re-seed) |
| `trader_pnl_daily` | AMT / month / (mint, trader, day) / 90 d | 147.0 M | 10.27 GiB | 24 | 2 | |
| `holder_state` | RMT(ver) / none / (mint, owner) / none | 161.7 M | 8.74 GiB | 16 | 1 | |
| `mint_daily` | AMT / month / (mint, day) / none | 6.59 M | 1.68 GiB | 46 | 19 | MV filter `block_time >= 2026-08-07`; ordinal uses `cityHash64(signature)` only, **not** the `tx_index` ordinal candles use |
| `trades_unpriced` | RMT / day / (reason, mint, slot, signature, event_index) / 30 d | 29.8 M | 2.82 GiB | 110 | 29 | the only fact table with ZSTD on its strings |
| `mint_price_summary` | AMT / tuple() / mint / none | 2.38 M | 131 MiB | 9 | 1 | `ath_high = max(high)` from `candles_1s` only |
| `creates`, `token_card`, `coverage`, `holder_book_meta`, `graduations`, `cohorts`, `holder_snapshots`, `wallet_links`, `pools`, `dex_checked`, `exec_fee_inflated` | RMT(version col) / none or tuple() / mint or (chain, mint) or wallet / none | 0.17-4.2 M each | 6 MiB-2.07 GiB | 5-14 each | 1 | point-lookup tables; `token_card` alone has `index_granularity 1024` |
| `txs_undecodable` | RMT / day / (venue, window_start) / 14 d | 12.6 k | 7.0 MiB | 29 active / **1,170 inactive** | 10 | mutation-as-queue |
| `watermark` | RMT(updated_at) / none / id | 6 | 4.7 KiB | 1 / 114 inactive | 1 | heartbeat as inserts |
| 9 empty tables (`candle_unsafe_*`, `exports`, `mint_decimals*`, `trader_pnl_backfill_ledger`, `transfers_backfill_*`, `mint_daily_repair_pending`) | | 0 | | | | provisioned, unused |

Skipping indexes (§2.4): `trades.idx_trader` bloom_filter GRANULARITY 4 = **470.3 MiB / 200,170 marks**; `trades.idx_mint` bloom 56.5 MiB / 213,473 marks; `token_card.idx_name_ngram` 9.0 MiB; small symbol/name blooms on `creates` and `token_card`. Projections: only `creates.p_by_creator`. Codecs: `trades` has none except `block_time`; `trades_unpriced` uses ZSTD(1) on every string.

Dedup settings: `non_replicated_deduplication_window = 1000` on trades, transfers, candles_1s, candles_1m, mint_daily, trader_pnl_daily, holder_state, token_card, fee_claims, dex_orders, token_boosts; **0 on every other table**, including `mint_price_summary` and all state tables. `DuplicatedInsertedBlocks` = **38 since the restart** (35 days): block-level dedup effectively never fires, because no two inserted blocks are byte-identical (`storage-and-data.md` §1.7).

`min_age_to_force_merge_seconds` is set on **no** table.

---

## 6. Actual Production Workload

All numbers: `query-forensics.md` Part 1 (24 h = 2026-09-29 14:00 → 09-30 14:00 UTC; 7 d = 09-24 00:00 → 09-30 14:00).

### 6.1 Shape of a day

| Class (24 h) | Count | read_rows | read_bytes | result_rows | p50 / p95 / p99 |
|---|---|---|---|---|---|
| SELECT finished | **1,473,863** (17.1/s) | 668.9 G | **51.30 TB (46.66 TiB)** | 147.1 M | 7 / 136 / 987 ms (exact quantiles 7 / 129 / 948) |
| SELECT killed while running | **2,917** | 126.7 G | **15.69 TB (14.27 TiB)** | 0 | 15.0 s / 60.0 s / 60.1 s |
| SELECT rejected before start | 7,411 | 0 | 0 | | Code 164 = 5,051 in the first 14 h of 09-30 |
| INSERT | 284,644 (3.3/s) | | 1.51 TB | written 1,263 M rows (re-seed day; steady-state 106-190 M) | 2 / 69 / 99 ms |
| ALTER | 6,432 | | | | 21 / 950 / 1,162 ms |
| lightweight DELETE | 102 (0 on 4 of 7 days; 530 / 748 / 508 on 09-27..29) | | | | **5.1 s / 8.8 s / 10.1 s** |

Amplification: **4,547 rows read per result row, 2,179 bytes read per result byte** (finished SELECTs). Killed SELECTs read 15.69 TB = **23.4 % of every SELECT byte**: one byte in four is read by a query that then dies.

Day by day (7 d): 61.7 / 71.8 / 62.7 / 66.4 / **107.4** / **95.3** TB read on 09-24..09-29; p95 68 → 109 → 114 → 90 → **619** → **509** ms. The two heavy days coincide with the `candles_1m` re-seed (`written_rows` 1.23 G and 1.28 G on 09-26 and 09-29 vs 106-186 M on other days) and the lightweight-DELETE windows (530 / 748 / 508 deletes on 09-27..29 at p50 4.2-4.8 s). The first 14 h of 09-30 ran at a **32.5 TB/day pace**: the workload is 2-3x lighter when the re-seed and the deletes are not running.

### 6.2 Who reads (lane by `priority`, 7 d)

| Lane | Outcome | Calls | read_bytes | Azure Blob bytes | CPU core-s |
|---|---|---|---|---|---|
| background (st-indexerd, `priority 10`, `max_threads 1`) | finished | 7,832,915 | 429.97 TB | 2,175 GB | 489,600 |
| background | killed | 14,461 | 65.16 TB | **7,347 GB** | 95,019 |
| interactive (`priority 1`, `max_threads 4`) | finished | 1,808,991 | 30.39 TB | 2.0 GB | 35,710 |
| interactive | killed | 582 | 2.83 TB | 3.0 GB | 2,948 |
| unlaned (st-api, `default` profile, 600 s) | finished | 699,175 | 22.18 TB | 0.5 GB | 24,995 |
| unlaned | rejected | 8,523 | | | |

Background = **89.9 % of SELECT bytes and 90.2 % of SELECT CPU**; killed background queries alone burn 14.7 % of all SELECT CPU and pull **77.1 % of all Azure egress** (7,347 of 9,527 GB). Interactive traffic touches Blob for 0.05 % of Azure bytes (not "never", but negligible). 100 % of SELECTs arrive over HTTP from `clickhouse-rs/0.13.3` (st-indexer) or a bare reqwest client (st-api); `client_name` and `log_comment` are empty on every read.

The per-call `max_execution_time` is the real deadline signal. The heaviest bucket is `60 s / background / 1 thread` (531,859 calls, 20.8 TB); the counter-rebuild family runs with a **descending deadline ladder (15, 14, 13 ... 3 s)**, i.e. each retry re-reads the same mint with a shorter deadline (`query-forensics.md` §1.6).

### 6.3 Exceptions (7 d)

| Code | Meaning | 7 d count | Work discarded |
|---|---|---|---|
| 159 | TIMEOUT_EXCEEDED | **14,174** (1,578 in the first 14 h of 09-30) | 67.06 TB read, **7,317 GB Azure** |
| 164 | READONLY (in-statement SETTINGS on a POSTed query) | **8,506** (bursty: 0, 246, 544, 505, 0, 2,160, 5,051 per day) | none read, but the feature behind it fails 100 % when it runs |
| 158 / 307 | TOO_MANY_ROWS (rejected at index analysis) / TOO_MANY_BYTES (mid-read) | 755 / 312 | 0 / 0.52 TB |
| 241 | MEMORY_LIMIT_EXCEEDED | 450 | 0.67 TB |
| 394 / 210 | cancelled / network | 116 / 77 | |
| 202 / 252 | too many simultaneous / too many parts | **0** | |

The timeout p50 moved from 11 s (09-24) to 15 s (09-26 onward): the caller raised its deadline; the queries did not get cheaper.

### 6.4 The two workloads inside the one workload

1. **Point lookups**: ~1.02 M calls/day (69 % of all SELECTs) on `coverage`, `token_card`, `holder_book_meta`, `creates`, `graduations`, `mint_daily`, `holder_snapshots`, `mint_price_summary`, `cohorts`, `wallet_links`; each returns 0.08-1 row and reads 8.5 k-157 k rows because it opens every part of the table at 8,192 rows per granule (parts/call 5-41). Bytes: ~3.2 TB/day (5 %); CPU ~10 %.
2. **Single-mint scans of `trades`**: families 1-8, 10, 11, 17 of Part 2.1 = **51.9 TB = 77 % of all SELECT bytes** in 24 h, 35 % of CPU from the counter-rebuild pair alone, and every one of the 2,917 daily kills.

Everything else (tape, wallet PnL, charts, classifier, creates paging, transfers per mint) is under 10 % of bytes.

---

## 7. Query Forensics

Family tables with SQL are in `query-forensics.md` Part 2. The table below is the 24 h top by bytes, annotated with the code that emits it and what the product does with the answer. Code locations from `sections/E1-readpath-1-9.md` and `code-trace.md` (E2).

| # | Family (hash) | Calls / day | rows per call | read_bytes | p95 | killed | Caller and trigger | Why it costs this |
|---|---|---|---|---|---|---|---|---|
| 1 | counter rebuild `count/countIf/sum(fee...) FROM trades WHERE mint=? [AND slot>=?]` (1980060604353290175) | 17,596 | 8.70 M | **19.45 TB** | 15.0 s | **2,202** (12.5 % of calls = 62 % of the family's bytes and 97 % of its Azure bytes) | st-indexerd `trade_backfill.rs` `rebuild_counters` (background): token-card counters WITH fees; the `mint_daily` rollup exists but the fee tier is gated closed by construction (`fee_model_current = 0`, cutover 08-07 < 08-14) | slot-first key: an old mint touches every part the bloom filter admits (finished calls avg 11.6 parts / 0.48 GB; killed calls avg 269 parts / 5.5 GB) |
| 2 | same, second text (9599371870107165099) | 4,646 | 20.6 M | 6.61 TB | 14.0 s | 397 | same | same |
| 3 | exec-fee `sum(network_fee + counted_tip + router_fee ...) WHERE mint=?` (4173943633693313223) | 5,982 | 17.2 M | 5.70 TB | 1.3 s | 6 | `rebuild_exec_fees` (background); unbounded arm | lifetime scan per mint |
| 4 | classifier `GROUP BY mint` price-from-reserves (6915726780342715240) | 396 | 55.1 M | 4.84 TB | 39 s | 1 | pro-trader classifier / mint classification (background, 300 s deadline, 353 MB avg) | whole-day partition scans at 1 thread |
| 5 | `min(slot), max(slot), count() WHERE mint=?` (6421796252461947740) | 4,868 (**138,657 in 7 d = 115.9 TB, the #1 family of the week**) | 16.5 M | 4.24 TB | 1.2 s | 7 | bounds probe for the read ladder; its **bounded sibling (15163968441040966627) reads 221 rows in 4 ms**: same information, 75,000x cheaper when `slot >= first_slot` is known | unbounded lifetime scan |
| 6 | exec-fee with slot bound (11405674566686903450) | 20,882 | 1.77 M | 3.96 TB | 0.4 s | 91 | bounded arm of #3 | bound floor on a slot-first key |
| 7 | trade tape page (9667143818541094294) | 441 | 35.3 M | 2.48 TB | 3.8 s | 15 | st-api terminal trades tape (interactive) | `ORDER BY ... DESC LIMIT` over every bloom-admitted granule |
| 8 | `min(slot) WHERE mint=?` (2047730818414740887) | 2,453 | 16.4 M | 2.13 TB | 1.9 s | 0 | cohort birth probe | lifetime scan |
| 9 | `creates FINAL` slot-window paging (1791188618526584210) | 7,195 | 4.16 M | 2.08 TB | 1.1 s | 0 | new-token sweep; `FINAL` over a 4.2 M-row RMT keyed by mint, filtered by block_time | key/filter mismatch |
| 10 | buyers union trades ∪ trades_unpriced (11105056517820972097) | 19,115 | 1.28 M | 1.70 TB | 0.8 s | 0 | first-buyers probe | two bounded scans, 107 parts/call |
| 11 | ATH `maxIf(price)` raw (15715532394523269787) | 2,026 | 9.9 M | 1.14 TB | 4.3 s | 48 (307) | ATH fallback when `mint_price_summary` is not "covered" | lifetime scan |
| 12 | per-mint top traders 7 d (`WHERE mint=? AND trader != '' ... GROUP BY trader`, 3 variants; AUD labels these "wallet PnL") | 2,508 | 1.5-22.7 M | 1.65 TB | 2.5 s | 41 | terminal top-traders panel (interactive) | mint scan on the slot key. The only true wallet shape (`WHERE trader = ?`, no mint) is h2664981656471057576: 148 calls/day, 9.0 M rows/call, **unlaned**, served by the 470 MiB `idx_trader` bloom |
| 13 | `coverage WHERE mint=? ORDER BY updated_at DESC LIMIT 1` | **225,699** | 54.5 k | 0.68 TB | 7 ms | 0 | indexer coverage probe before every rebuild | parts x 8,192 floor (8.3 parts) |
| 14 | `mint_daily` min/max/sum and counters (2 shapes) | 123,281 | 157 k | 1.07 TB | 30-41 ms | 5 | rollup point reads | 46 parts x 8,192 |
| 15 | `token_card DISTINCT mint ... mint > ? LIMIT 2000` | 9,364 | 1.03 M | 0.52 TB | 327 ms | 0 | full-catalogue cursor walk; **225 MB avg memory per call** (DISTINCT + ORDER BY, 1 thread) | reads the whole table per page |
| 16 | `creates WHERE mint=? LIMIT 1` | 126,880 | 68.4 k | 0.46 TB | 11 ms | 0 | genesis lookup | 11 parts x 8,192 |
| 17 | `count() WHERE mint IN (...) AND toYYYYMMDD(block_time)=?` | 395 | 18.4 M | 0.44 TB | 1.0 s | 0 | day cohort count | IN-list on a slot key |
| 18 | `holder_book_meta ... LIMIT 1 BY mint` | 127,976 | 42.5 k | 0.31 TB | 15 ms | 5 | holder meta lookup | 8.7 parts x 8,192 |
| 19 | mint classification per day (4017208419281903905) | 335 | 4.2 M | 0.31 TB | 17.5 s | 0 | classifier | day scan, 1 thread |
| 20 | `holder_state` owners per mint (5 text variants) | ~3,600 | 1.6 M | 0.4 TB | 0.3-1.4 s | 5 | holder book rebuild | `argMax(..., ver)` over 22 % unmerged duplicates |

**Zero-result scans.** Two families return nothing for every call and still read hundreds of millions of rows a day: `mint, argMax(price_sol, ord_pos), ..., sumIf(sol_amount, ts >= now()-300) FROM trades` (141 calls, 726 M rows, 0 results) is the `/search` cold-token raw fallback (`search_ch::metrics_sql_inner`, 30-day window over dormant mints), and `DISTINCT signature FROM trades WHERE mint IN (?) AND signature IN (...)` (274 calls, 671 M rows, 0 results) is st-api's daily J5 parity probe (`consistency_parity::probe_sql`). The descending 15 → 3 s deadline ladder is `gap_heal`'s 15 s `REBUILD_WALL_BUDGET` handing each heal-touched mint the remaining seconds as its counter-rebuild deadline (`gap_heal.rs:152-176`, `:5741-5757`). The Code-164 storm is `transfers_backfill::traded_filter_sql` (`:352-355`), one call per `creates` page: its inlined `mint IN (...)` list pushes `clickhouse-rs` to POST with `readonly = 1`, under which the guard settings are rejected; the transfers backfill's traded-scope walk has therefore been failing 100 % since 09-29 18:00 (7,236 calls in 20 h).

**Text churn hides families.** Three families that dominate the week are absent from the 24 h list because their SQL text changed mid-week (`min/max slot` 138,657 calls / 115.9 TB; counters v3 57,471 calls / 35.2 TB / 5,134 kills / the only family to hit the 4 GB memory cap; the older ATH text 19,775 calls / 29.3 TB / 1,855 kills). A shape catalogue keyed on `normalized_query_hash` alone misses them; the `log_comment` shape id PROP asks for is the right fix.

**Bounds are not the lever AUD thought.** The counter-rebuild family is *fully bounded* (`mint = ? AND slot >= ? AND block_time >= ? AND slot <= ?`, `query-forensics.md` §3.1) and still reads 8.7 M rows per call; 70.1 % of mint-filtered trades bytes already carry a slot/time bound, only 21.8 % are unbounded (5 families). The killed calls of the bounded class touch 280 parts each vs 35 for the finished ones: an old mint's bounded window spans hundreds of Blob parts, and on a slot-first key the bloom filter admits a granule from each. Bounding can remove at most 22 % of trades bytes; the sort key removes the rest.

**The 09-28/29 latency plateau was a query-text swap, not the deletes.** SELECT p95 sat at 432-791 ms from 09-28 01:00 to 09-29 17:59 UTC. Lightweight DELETEs started 09-27 07:00 with no p95 change and ran at the same rate throughout; ALTER UPDATE mutations ran at 200-290/h in every regime including the quiet 09-30 hours (p95 37-128 ms); no re-seed ran in the plateau. What changed at 09-28 01:00 was that the bounded counter/exec-fee pair (h1980…, h11405…) was replaced by an unbounded pair (h9599…, h4173…: 17-19 M rows and ~225 parts per call); at 09-29 18:00 the bounded pair returned and p95 fell within the hour (`query-forensics.md` Part 7). AUD §E.4 attributes the window to the deletes; the evidence says the read path's own text change did it. Re-seeds cost ~+100-150 ms of p95 while they run.

**Charts.** The 1 s chart (37,612 calls/day) reads 20 k rows / 4.5 parts per call at p95 27 ms. The 1 m chart reads **664 k rows / 100 parts per call** at p95 97-842 ms to return 6-31 buckets (`query-forensics.md` §8.2): the 366 day-partitions of `candles_1m` put every mint in every part. Month partitions on 1 m are worth ~100x on this shape.

**Verdict on AUD §D/§F.** Every headline number re-measured within 5-10 % (49.1 TiB vs 46.7 TiB finished + 14.3 TiB killed; 2,915 vs 2,917 kills; 7/132/879 vs 7/129/948 ms; families 1-20 same hashes, same order). Corrections: (a) AUD's "86 % background / interactive never touches Blob" is 89.9 % / 0.05 %; (b) "1.26 G written rows/day" is a re-seed-day figure, steady state is 106-190 M; (c) "164 lightweight DELETE/day" is 0 on four days and 508-748 on three; (d) "308 DROP PARTITION/day" is 101/day average (668 in 7 d, `candles_1m` only); (e) "73k Code 159 in 7 d" is the 35-day counter; the 7 d log holds 14,174; (f) the MV fan-out is 2.84x written rows per trade row (55.6 M written for 19.57 M trades), not 6x; (g) the family AUD calls "wallet PnL" is per-mint top traders.

---

## 8. Ingestion Forensics

Sources: `sections/A-ingestion.md`, `code-trace.md` A2/C, `query-forensics.md` Part 5, `storage-and-data.md` §3.6-3.8, `infra.md` §4.

### 8.1 The pipeline as it runs on prod (`99a7270df`, manifest `k8s/frankfurt/apps/st-indexerd.yaml`)

```
LaserStream gRPC, commitment Processed (ST_PUMP_COMMITMENT unset), filters: transactions + blocks_meta + accounts(Pyth, program_data); NO slots filter → no SlotStatus frames ever arrive
  → decoder/handlers → WriterEvent → ONE bounded mpsc(100,000) (hard-coded, clickhouse.rs:161); 229 try_send sites: full channel = row dropped from RAM, counted, watermark regressed for the gap healer
  → single writer task:
      live batch: CH_WRITER_BATCH_SIZE 5,000 rows (prod default) OR CH_WRITER_MAX_BATCH_AGE_MS 5,000 (code default 1,000; clamp 50..10,000)
      routing by partition age: block_time ≥ 2 UTC days old → old-partition lane (25k-row seal / 50k-row INSERT / 5 min age / 120 s timeout / shed after 10 sealed failures); else live
      pre-flush: RecentTradeKeys door (400k keys) + committed-frontier probe (5 s per try, 12 s wall, FAIL-OPEN → unfiltered insert + cells to rollup_repair)
      INSERT RowBinary via clickhouse-rs 0.13.3, max_insert_threads 1, max_insert_block_size 100,000, NO client timeout, retries 1/4/16 s x3, exhausted → rows cleared from RAM, flush_errors++
      options: insert_deduplication_token = tb2:<sha256(batch)>:<n>, deduplicate_blocks_in_dependent_materialized_views = 1, query_id, log_comment = lane=…
      ~20 small-table inserters: CH_SMALL_TABLE_BATCHING=1, age 5,000 ms, no token, buffer discarded on commit failure; slot_expected 5 s; watermark 10 s
  shutdown: stop arm first in the biased select; channel never drained; no preStop; grace 60 s (code assumes 120 s); RollingUpdate maxSurge 1 / maxUnavailable 0 with a shadow-standby handover
  resume: ST_RESUME_FROM_SLOT=0 (kill switch off), ST_RESUME_FROM_FRONTIER=1
```

### 8.2 Measured behaviour

| Measure | Value | Source |
|---|---|---|
| trades INSERTs/day | 38,412 (24 h mixed window); steady 17-20 k at 5 s; 98.7 % `lane=live` | Part 5.1-5.2 |
| cadence | p50 gap 4.99 s (last 2 h); 4.9 s → 4.27 s → **1.0-1.35 s from 09-26 16:00 to 09-29 20:59** → 4.0-4.5 s; a 3-hour ramp on both ends (a rolling change across writers, not one restart) | Part 5.3 |
| rows per insert | ~1,450 → ~2,500 written rows at the slow cadence; 170-320 rows per part during the 1 s regime | Part 5.3, §3.8 |
| insert latency | p50 64 ms / p95 106 ms on trades (the 5 MV folds run inside the insert), 1-3 ms on other tables; insert p50 36 → 64 ms over the week as batches grew | Part 5.1 |
| MV fan-out | 2.84x written rows per trade row (55.6 M for 19.57 M); `candles_1s_mv` is the slowest link (p50 18 ms); 0 MV exceptions in 7 d | Part 5.4 |
| failed inserts | 0 in `query_log` (7 d); `system.events` FailedInsertQuery 6,362 in 35 d (~180/day) and `CANNOT_PARSE_INPUT_ASSERTION_FAILED` 9,073 (257/day): they fail before query registration, so the table is UNKNOWN from ClickHouse; both spike with the insert spikes (863 on 09-27, 999 on 09-30) | Part 5.6, `infra.md` §3 |
| indexer-side counters (7 d) | 2,214,743 committed inserts / 12,462 failed (0.56 %) / 14,783 flush errors; 224 M trade rows inserted, **5.70 M dropped**, 4.92 M dedup_preexisting, 302 k in-batch dups; queue saturated 438,684 events; 69,295 snapshot flush failures; duplicate band rows 7.11 M; recount phantom rows 25,510, missing rows 1.56 M | `infra.md` §4 |
| late rows | p50 3.08 s, p90 5.43 s, p99 6.37 s (= the 5 s batch age + confirmation of nothing); 0.062 % > 1 h; 0 ≥ 2 d | §4.4 |
| next-day re-fills | 330-526 k rows/day written on the following day for 12 of 16 days 09-09..09-24; a 277 k-row backfill into 19 old partitions on 09-26; both stopped after the 09-25 deploy | §4.4 |
| duplicates | 0 exact-key duplicates on a day-old partition; 79-131 fork re-lands/day (same signature, slot +6..29, ingested 8 min-1.7 h later); `mint_daily_confirmed` recorded 22.9-39.4 % duplicate rows/day for 08-01..08-10 (cold, unverified since) | §4.3, `correctness.md` §12 |
| slot coverage | 322,417 slots with trades on 09-29 = 99.9 % of the span, largest gap 8; `slot_expected` 0.011 % short | §4.5 |

### 8.3 Verdict on the proposed contract (PROP §5)

| PROP rule | Evidence verdict |
|---|---|
| durable queue with spill, never drop | **needed**: 5.70 M rows dropped in 7 d by the indexer's own count; the channel is abandoned on stop |
| 20 k-row / 5 s batches | 5 s is proven; 20 k rows is 4x today's ceiling and only binds at ≥ 4x volume; fine |
| deterministic token per chunk, durable before send | **needed, but as an upgrade**: the content-hash token exists; it does not survive a re-seal |
| `deduplicate_blocks_in_dependent_materialized_views = 1` | already sent per query; move to the profile |
| lanes column + log_comment | log_comment exists on inserts only |
| INSERT timeouts | needed: none today |
| preStop drain | needed: none today; grace 60 s vs 120 s assumed |
| forks: judge after the fact, tombstone | **replace** with the Confirmed gate (§24 D5) |
| single `clickhouse` client with a pool | needed (ad-hoc clients per call, e.g. coverage reads open a new client per request, `completeness.rs:111-128`) |

---

## 9. Trade Architecture Review

Trace of a trade (`sections/A-ingestion.md`, `code-trace.md`, `sections/D-candles.md`):

```
Solana → LaserStream (Processed) → laser.rs subscription → venue decoders (pump.fun, pumpswap, meteora damm_v2/dbc, raydium clmm, whirlpool, stonkfun, bonk, boop, moonit, heaven, ...) → parser (side, amounts, reserves, fees, tx_index since 0124, pre/post price since 0121, ohlc_main since 0126)
  → validation: unpriceable (dust, exotic quote) → trades_unpriced; undecodable → txs_undecodable; second leg sharing (signature, event_index) on another mint → DROPPED (key_collision, ~3,000 rows/day, F-153)
  → dedup: RecentTradeKeys door + frontier probe (fail-open); fork copies: writer keeps the first (fork) copy, the confirmed copy lands later via heal (fork_reinclusion, 79-131/day)
  → ClickHouse trades (slot-first) → 5 MVs → API: tape (st-api, bounded by mint + 72 h), counters (indexer rebuild via mint_daily gate else raw), top traders (7 d bounded then a raw lifetime scan), charts (candles) → frontend (WS for the live edge, HTTP polls: /candles every 2 s per open chart)
```

Measured facts that shape the design: 18.2 M trades/day = 17.31 M signatures (1.052 rows/tx); 86,884 mints/day with p50 7 / p90 245 / p99 3,363 / max 217,599 trades per mint; top 1 % of mints = 45.8 % of rows; venue mix pump.fun 67.3 %, damm_v2 16.3 %, dbc 5.3 %; 5.33 % non-SOL quote; 75 % of rows have no parser price; 1.4 M rows/day diverted to `trades_unpriced` (7.7 %); burst: **UNKNOWN** at the second level (the writer batches; `slot_expected` would give per-slot counts but was not aggregated to a peak); the ordering is by slot with a `tx_index` tie-break since 0125.

Verdict on PROP's `trades_hot` / `trades_cold` / `pulse.trades = Merge`: the row model (key, version, tombstone, `lane`, codecs) is right; the physical split is not the best answer for this workload (§24 D1, D2). The target is one month-partitioned table on local disk plus the slot-ordered `trades_recent` (§30.1-30.2, §32).

---

## 10. Candle Architecture Review

### 10.1 What runs today (code + DDL, `sections/D-candles.md`)

```
pulse.trades INSERT block (every ~5 s)
  └─ candles_1s_mv (0127 body, 4.7 kB: ord = (slot·2^30 + tx_index | hash30(sig), event_index); price_sol / open_price from parser
     fields with reserve fallbacks; is_dust; 10x exec-disagree guard; ohlc_eligible incl. ohlc_side_pool = 0 AND ohlc_main != 0)
        └─ candles_1s (AMT, day partitions, (mint, ts), 30 d)
              ├─ candles_1m_mv (argMinMergeState/argMaxMergeState re-fold, unchanged since 0015) ─▶ candles_1m (AMT, DAY partitions, 365 d)
              └─ mint_price_summary_mv (max(high), min/max ts) ─▶ mint_price_summary
read: terminal/candles.rs — sub-minute resolutions from candles_1s, ≥ 1 m from candles_1m (TERMINAL_CANDLE_1M_READ = 1), coarser bars
      folded at read with toStartOfInterval + -Merge; 14 FE resolutions (1S…1440); open bucket from the in-RAM LiveBarBook; FE polls /candles
repair: lightweight DELETE per (mint, day) slice + re-fold via candles_1m_backfill_null (Null-table MV) from pulse.trades; per-day trust ledger
        (candle_day_trust), repair queue (candle_repair_queue), seed_version ledger; formula version 127, "effective since" 2026-11-08 (future)
```

There are exactly two physical rungs (1s, 1m). No 5m/15m/1h tables exist anywhere in migrations or crates (`D.1.5`). The FE ladder is `1S 5S 15S 30S 1 3 5 15 30 60 240 360 720 1440`.

### 10.2 Correctness, measured (`correctness.md` §1-2)

| Check | Result |
|---|---|
| 1m vs 1s rolled to 1 minute, 20 mints, 9,724 buckets on 2026-09-29 | **MATCH**: 0 missing either side, OHLC identical, counts identical, volumes identical to 1e-15 relative (Float64 summation order) |
| 1m/1s vs raw recomputation with the exact 0127 body, 7 windows / 37,666 raw rows | counts, volumes, bucket coverage **MATCH** everywhere; 0 duplicates, 0 phantom/late rows in the sampled windows |
| OHLC vs raw | **MISMATCH only for buckets folded before 2026-09-29 18:00:27 UTC** (the moment `candles_1s_mv`, `trades_ohlc`, `candles_1s`, `candles_1m`, `mint_daily_mv` and `trades` were re-created): pumpswap rows with `post_price_sol = 0` store close = pre-trade price (46/60 buckets differ, ratio 0.9957-1.0020), pump.fun curve rows with `pre = post = 0` store open = post-trade price. Rows folded after 18:00Z match 100 %. |

So the fold pipeline is arithmetically correct; what is wrong in the stored history is **formula versioning**, not duplicates or forks: every formula change (0024, 0030, 0031, 0039, 0101, 0122, 0125, 0127) rewrote the MV in place, and the stored candles are a patchwork of eight formulas by fold time. The system compensates with the trust ledger and a Blob-reading re-seed (§20).

### 10.3 What the design must fix

1. **The re-seed reads raw trades from Blob for a year of days** (`INSERT INTO candles_1m_backfill_null SELECT ... FROM pulse.trades` per day: 1.23-1.28 G written rows on 09-26 and 09-29, the two 95-107 TB days). A formula change should never re-read cold raw data on the serving node.
2. **Lightweight DELETE as a repair primitive** (102-748/day, p50 4.2-5.1 s, p95 8-9 s) rewrites `_row_exists` across every part of the touched day partitions; the SELECT p95 was 509-619 ms on the two delete-heavy days vs 68-114 ms on the others (`query-forensics.md` §1.2).
3. **`candles_1m` has 366 day partitions / 629 parts for 4.74 GiB** and a 300-bar 1 m chart reads ~20 k rows (each partition contributes a granule).
4. **The 1 m rung inherits a formula it does not own.** Because 1 m is folded from 1 s states, a 1 s repair (REPLACE PARTITION or DELETE + re-fold) does not propagate; the repair job must rebuild 1 m separately, and today it does so from raw, not from the repaired 1 s.
5. **Every flush is a part in both rungs and in `mint_price_summary`** (~17 k flushes/day → ~17 k parts/day each, `part_log`, §14).

### 10.4 Alternatives considered

| Option | Verdict | Evidence |
|---|---|---|
| Keep 1s and 1m as MV targets, fold coarser at read (today's model) | **keep for 1s and 1m**; the read-time fold for 3/5/15/30 m from 1 m is 3-30 input rows per bar, measured chart reads are 11-27 ms p95 at 20 k rows/call and fall to a few hundred rows once 1 m has month partitions | Part 2.2 #10 (candles_1s chart 37,612 calls, p95 27 ms); §12 |
| PROP's 5m/15m/1h MV chain | **reject**: each rung adds one part per flush (3 x ~17 k parts/day) for bars that cost ≤ 15 (5 m), ≤ 60 (1 h) 1 m rows at read; the chain also multiplies the repair surface | §14 part arithmetic |
| A materialized 1 h rung for the 240/360/720/1440 bars | **yes, but not as an insert-triggered MV**: a 5-minute scheduled job writing closed hours from `candles_1m` into a `ReplacingMergeTree` keyed (mint, ts) with plain columns (open/high/low/close computed with -Merge at write). Idempotent (a re-run replaces), 288 parts/day, no aggregate states to carry, rebuildable from 1 m at any time. In 24.8 refreshable MVs are experimental; use the job, or `REFRESH EVERY 5 MINUTE` after the 25.x upgrade | a 300-bar 1-day chart from 1 m would read 432 k rows; from 1 h it reads 7,200 |
| Refreshable / scheduled aggregation for 1s and 1m | reject: bots and the terminal read closed 1 s/1 m bars within seconds; a scheduled fold adds ≥ 30 s of staleness where the insert-triggered MV costs one small block per flush | `TERMINAL_CANDLE_*` read path, FE poll every 2 s |
| SummingMergeTree | reject: open/close need `argMin/argMax` with an ordinal; AMT already provides sums | DDL |
| Application-level aggregation (indexer writes closed candles) | reject as the primary path: the MV is auditable against `trades_ohlc` (0128 pins identical expressions by test) and cost is one small block per flush; keep the in-RAM `LiveBarBook` for the open bucket only | `D.1.6` |
| Versioned candle rows (a `version` column + argMax at read) | reject: every read of every bar would carry the version merge; partition swap is the cheaper and simpler repair for whole days, and single-mint repairs become rare once phantoms are excluded at ingest (§8, §20) | |

### 10.5 Decision (details in §31)

- Rungs: `candles_1s` (MV, AMT, day partitions, 30 d) and `candles_1m` (MV chained from 1 s exactly as today, AMT, **month partitions**, 13 months) plus `candles_1h` (scheduled RMT rollup-of-rollup from 1 m, 13+ months). All other resolutions fold at read.
- Formula changes are versioned: a new MV body is deployed together with a `formula_version` column on the rungs and an explicit rebuild of the affected window from `trades` (hot window) into a scratch table swapped in with `REPLACE PARTITION`; history older than the hot window keeps its formula unless a product decision funds a cold rebuild (from local disk, never from Blob; §35).
- Repair never uses `DELETE`: partition-level `REPLACE PARTITION` per (table, day/month), finest rung first, then the 1 h job re-derives its hours.
- Phantom (forked-slot) rows are excluded **before** the MV sees them (§8, §33); the candle repair queue then only carries formula changes and late history walks.

---

## 11. Storage Review

### 11.1 Where the bytes are (`storage-and-data.md` §2.2, §3.1-3.3, §3.10)

| Location | Bytes | What |
|---|---|---|
| local `default` (P20, 503.65 GiB) | 252.24 GiB used (50.1 %) | `pulse` hot parts ~192 GiB (trades 144.92, candles_1s 12.91, trader_pnl_daily 10.27, holder_state 8.74, candles_1m 4.74, unpriced 2.82, cohorts 2.07, mint_daily 1.68, transfers 1.37, creates 1.17, rest < 3) + system logs 11.58 GiB + Blob cache 44.97 GiB + inactive parts ~1.2 GiB |
| Blob `ch-cold` | 175.8 GiB | trades 138.44 GiB / 1,365 parts / 451 partitions (2024-08-20 → 2026-08-16); transfers 37.38 GiB / 1,936 parts / 859 partitions (2024-01-29 → 2026-08-30) |

`trades` is **173 B/row on disk** across the table (283.36 GiB / 1,758.7 M), not the 213 B/row AUD quotes (that is today's unmerged partition). Column shares: `signature` **50.55 %** (ratio 1.02), `trader` 19.25 % (1.35), together 69.8 % of the table with no codec; `transfers.signature` is 65.6 % of its table; `holder_state.owner` 77.4 %; `trader_pnl_daily.trader` 56.5 %; `mint_daily.first_sig + last_sig` 72.7 %. Base58 text keys are the storage problem on every table, not only on trades.

The columns added on 2026-09-29 18:00:27 UTC (`pre_price_sol`, `post_price_sol`, `ohlc_side_pool`, `tx_index`, `ohlc_main`; `quote_*` on 09-26) physically exist in 21.3 M rows (1.2 % of the table); every older part serves their defaults, and on 09-29 itself 68.7 % of rows (the pre-deploy writer epoch) hold defaults for all of them. Post-deploy, `post_price_sol` is still 0 on 16-22 % of rows and `pool = ''` on 24-32 %.

### 11.2 Growth (measured, not modelled)

| Signal | Value | Source |
|---|---|---|
| trades rows/day | 15.1-21.0 M (09-01..09-29), 18.2 M on 09-29 | §4.1 |
| trades bytes/day (steady state, after merge) | ~2.9-3.3 GiB/day at 173 B/row; 4.59 GB/day inserted before merge | §3.6 |
| local disk growth | 4.16 GB/day (14 d), 4.88 (7 d), 5.55 (last 4 d) per AUD §B.3; PVC series in `infra.md` §2 | |
| Blob growth | +0.83 GB/day (TTL moves: 755 MovePart events for transfers in 6.6 d; trades TTL moves currently lag: 11 partitions 20260806..16 straddle both disks) | §3.4, §3.7 |
| rows/month | Jun 88 M → Jul 300 M → Aug 560 M → Sep ~536 M (metadata by partition prefix) | §4.1 |

### 11.3 Merge amplification and the write side (§3.6-3.8)

| Table (24 h) | NewPart | inserted | merged (written) | amp | note |
|---|---|---|---|---|---|
| trades | 37,524 | 4.59 GB | 30.66 GB | 6.7x | max merge 21.7 s |
| candles_1m / candles_1s / trader_pnl_daily / mint_daily / mint_price_summary | 39,021 / 37,571 / 37,493 / 37,493 / 37,540 | 4.07 / 1.00 / 1.36 / 1.12 / 0.24 GB | 21.2 / 14.1 / 18.3 / 13.9 / 13.6 GB | 5.2 / 14.2 / 13.5 / 12.4 / **56.2x** | one part per trades insert each |
| slot_expected / holder_book_meta / coverage / exec_fee_inflated / quote_price_log / creates / fee_claims / venue_reconciler_price_events | 17,250 / 17,871 / 6,028 / 5,436 / 17,877 / 16,963 / 9,574 / 971 | 5-70 MB each | 14.8 / 15.9 / 4.2 / 4.1 / 14.3 / 11.3 / 6.1 / 0.9 GB | **700 / 280 / 514 / 595 / 204 / 192 / 288 / 733x** | tiny inserts into single-partition RMTs rewrite the whole table hundreds of times a day |
| watermark (6 rows) | **16,536** | 16 MB | 3 MB | | a heartbeat as inserts |
| txs_undecodable | 1,440 | 3 MB | 0.6 GB | | **142,041 MutatePart visits/day** from ~6,700 ALTER UPDATEs |
| **all `pulse`** | **~495 k** | 17.9 GB | **~254 GB** | 14.2x | in the 09-26..29 regression window; steady state ~300 k parts and ~150 GB (§3.8) |

OS write bytes since restart: 550 GB/day (`system.events`, §1.7); OS reads 8.57 TB/day. The write side is not what saturates the disk (writes are ~5 MB/s); the reads are. Merge amplification matters for part-count hygiene and CPU, not for the disk ceiling.

### 11.4 Tiering behaviour, measured

- 1,067 of 1,365 trades Blob parts are < 10 MiB (0.29 % of Blob rows); median Blob part 48.7 KB; 23 parts > 1 GiB hold 40 % of Blob rows. Transfers: 1,784 of 1,940 Blob parts < 10 MiB.
- Three partitions hold 27 % of all Blob parts: transfers 20260825 (321 parts = `MaxPartCountForPartition`), transfers 20260827 (291), trades 20260731 (293). `prefer_not_to_merge = 1` on the cold volume means they never compact.
- History-walk dust: 384 trades Blob partitions dated 2024-08 to 2026-05 hold 141 k rows / 22.4 MB but are 23 % of Blob parts and 76 % of Blob partitions; transfers 739 dust partitions / 834 parts for 104 k rows.
- Blob cache: 44.97 GiB of 45 GiB; 11.8 GB/day written = 11.8 GB/day evicted (steady-state thrash); lifetime byte hit 81.1 %; 1.72 M `AzureGetObject`/day; 2.14 TB/day from Azure; 75.6 % of Azure bytes in the 7 d log belong to SELECTs that were then killed (`query-forensics.md` §1.5).
- Mark cache: 2 GiB / 7.07 M files "full", but trades needs only 225,470 marks (27.7 MB of `.mrk`); > 95 % of the cache entries belong to parts that no longer exist (part churn), so the "full" cache is not the hot set and raising it buys nothing; miss rate 0.23 %.

### 11.5 Verdicts

| Aspect | Verdict |
|---|---|
| hot/cold with TTL moves + `prefer_not_to_merge` | wrong as operated: it freezes whatever part shape reaches Blob (dust), splits partitions across disks (11 straddling), and its read latency/error profile sits inside the interactive path only because of the key. AUD's diagnosis is right |
| Blob as the cold serving tier at all | not justified by product need (cold reads after the re-sort ≈ history walks and cohort probes) nor by cost ($3-4/month storage vs disk, §39); justified only as archive and backup target |
| local disk sizing | P20 is the saturated resource today (65 % avg / 87 % p95 busy, 47 % of samples over the 150 MB/s cap, AUD §B.3; re-verified in `infra.md` §2) and it will hold ~1 TiB of single-tier data at 13 months; P30 now, PSSD v2 / P40 within 9 months |
| index/projection/MV overhead | `idx_trader` 470 MiB, `idx_mint` 56 MiB, `p_by_creator` 260 MB, MV targets 30 GiB: all modest; the cost of MVs is parts and merges, not bytes |
| backups | none (sidecar never deployed; `infra.md` §6) — P0 before any DDL |

---

## 12. Partition Review

| Table | Partition key | Partitions | Parts/partition (p50 / max) | Verdict |
|---|---|---|---|---|
| trades | day | 507 (56 local, 451 Blob) | Blob: 1 (dust) / 293; local 4-8 / 15 | day is right for TTL-by-part and for the few `toYYYYMMDD(block_time)` readers, but every single-mint read pays one granule per part per partition (§13). On Blob, 451 day partitions for 15 months is the dust engine. **Target: month partitions on a single tier** (§30.1) |
| transfers | day | 889 (859 Blob) | 1 / 321 | same; worse |
| candles_1s | day | 32 | 3-12 | fine (30 d TTL drops whole days) |
| candles_1m | day | **366** | 1-2 | wrong: 365-day retention x day partitions = 629 parts, and the 1 m chart reads 100 parts / 664 k rows per call (`query-forensics.md` §8.2). **Target: month** |
| mint_daily, trader_pnl_daily | month | 19 / 2 | 2-3 / 12 | right |
| holder_state | none | 1 | 16 | right (partitioning by hash of mint rejected, §30.6) |
| state tables | none / tuple() | 1 | 5-14 | right; part count is the lever |
| slot_expected | day(flushed_at) | 22 | 2-3 | 700x merge amplification for 79 MiB; month or a `slot_ledger` keyed by slot range |
| txs_undecodable, programs_undecoded | day(window_start) | 10 / 6 | | fine once mutations stop |
| ops.* | month | 1 | 1-4 | right |

Partition pruning today: mint-keyed reads on trades get `Partition Condition: true` on every partition (EXPLAIN (1), (2): 1,670/1,670 parts pass the partition stage; only the bloom filter or `slot >=` reduces the set). Slot bounds never prune partitions. Time bounds (`block_time >= ...`) do prune, which is why the fully-bounded counter shape still costs 11-269 parts: the bound selects the mint's lifetime window in days, and every day is a partition.

Insert behaviour: `max_partitions_per_insert_block = 100` (throw). Live inserts touch 1-2 partitions; history walks touch one partition per historical day (374-384 dust partitions were created this way); a hash partition on `holder_state` would make every flush a 32-partition insert (§30.6).

Backfill/repair: PROP's partition-swap repair (`REPLACE PARTITION FROM pulse_repair.*`) is the right primitive and is cheaper by month for trades and rollups and by day for `candles_1s`; the repair unit must equal the partition unit, which is one more reason the serving partition should be the unit a repair can rebuild in one background pass (a month of trades = ~550 M rows ≈ 50 min at the ft-1 copy rate on 2 vCPU).

---

## 13. ORDER BY / Primary Index Review

### 13.1 What the live index does (EXPLAIN section of `storage-and-data.md`, re-run 2026-09-30 14:32 UTC)

| Query | Partition stage | PrimaryKey stage | Skip index | Selected |
|---|---|---|---|---|
| (1) `trades WHERE mint = M` (1,096 rows on 09-29) | 1,670/1,670 | 1,670/1,670 (key useless) | `idx_mint` bloom → **270 parts / 5,261 granules ≈ 43 M rows** | 39,000 rows read per row returned |
| (2) + `slot >= first_slot` | 1,670/1,670 | **20 parts / 1,352 granules ≈ 11 M rows** | bloom skips nothing inside | 10,000x |
| (5) `trades WHERE slot BETWEEN S AND S+1000` | 1/1,670 (slot→time not used; the day partition is found by minmax) | 1 part / 8 granules | | the shape the current key is built for |
| (3) `transfers WHERE mint = M` (mint-first key, day partitions) | all | PK → **868 parts, 7.0 M rows read, 371 MB, 460 ms for 6,485 rows** | | one granule per part that holds the mint |
| (4) + `block_time >= 2026-09-01` | 30 | 55 parts, 417 k rows, 20 ms | | 64 rows read per row |
| (6) `transfers WHERE slot BETWEEN` | | **1,641 parts / 15,703 granules = 32 % of the table** | | a mint-first key cannot serve a slot window |
| (7) `transfers WHERE mint = <2.39 M-row mint over 54 days>` | | **1,569 of 2,036 parts opened, 1,642 marks, 8.45 M rows, 553 ms, 0.35 ms per part**, 3.5 rows read per row returned, 0 Azure GETs (warm) | | cost = parts touched, not data volume |

Read (7) carefully: on a mint-first table the cost of a lifetime single-mint read is **parts touched x one granule**. With one part per day partition (as PROP's hot table and today's transfers) a 54-day mint opens 1,569 parts; with one part per month it would open ~2. That is the measured argument for month partitions and for aggressive closed-partition compaction, and it is independent of the hot/cold question.

### 13.2 Candidate keys against the measured workload (`query-forensics.md` §3.1-3.2)

| Candidate | Serves | Fails | Verdict |
|---|---|---|---|
| `(slot, signature, event_index)` (today) | 6 slot-window families (5,885 calls/day, 0.03 TB) | 94.8 % of trades calls and 98.8 % of trades bytes (57.3 TB/day) that filter by mint | reject |
| `(mint, slot, sig_hash, event_index)`, PK `(mint, slot)` | every mint-filtered shape incl. the 70 % that are already slot/time-bounded (PK range inside the mint); tape `ORDER BY slot DESC LIMIT` reads in key order | slot-window shapes (30-50x slower on ft-1) → `trades_recent` | **choose** |
| `(mint, block_time, ...)` | same as above for reads bounded by time | the writer's dedup key and the tape ordinal are slot-based; `block_time` ties within a slot; ft-1 chose slot for the same reason (runbook §1) | reject |
| `(block_time, mint)` / `(chain, mint, slot)` | time-window scans; multi-chain | single-mint reads become a scan of the window; `chain` has one value | reject |
| `(venue, mint, block_time)` | venue-scoped analytics | no reader filters venue without mint (Part 3: 0 families) | reject |
| `(trader, ...)` secondary copy | wallet page (148 calls/day, 9 M rows/call) | doubles the table | reject; projection on `trader_pnl_daily` (§16) |

### 13.3 Primary index parameters

| Table | Today | Measured effect | Target |
|---|---|---|---|
| trades | 8,192 (≈ 7,800 rows/mark, 225,470 marks, 27.7 MB of marks) | fine for range scans; the per-mint floor is granularity x parts | 8,192; PK `(mint, slot)` shorter than the sort key halves PK memory (23 MB today, trivial either way) |
| candles_1m | 8,192 | 664 k rows/call for 31 buckets | 4,096 + month partitions (parts are the bigger factor) |
| mint_daily | 8,192 | 157 k rows per point read (46 parts) | 1,024 + forced merge → ≤ 3 parts x 1,024 |
| state tables (`coverage`, `creates`, `holder_book_meta`, `graduations`, `cohorts`, `holder_snapshots`, `wallet_links`, `mint_price_summary`) | 8,192 (token_card 1,024) | 35-68 k rows per 0-1-row read | 512 (1,024 for > 3 M rows) + forced merge |
| `index_granularity_bytes` | 10 MiB (default, adaptive) | | keep |

### 13.4 Day vs month partitions on real data (ft-1, ClickHouse 25.3.8, `benchmarks-ft1.md` T1; must be re-run on 24.8)

Setup: the 19 data-bearing days of ft-1's mint-first `pulse.trades` (20260907..25), a deterministic 1/8 mint subset with full history per mint (40.07 M rows, 3.95 GiB per copy), copied into `bench.trades_day` (day partitions) and `bench.trades_month` (month partitions), measured before and after `OPTIMIZE FINAL`; 15 mints in three age tiers (≥ 15 days, 3-10 days, 1 day); medians of rows / marks / parts read.

| Shape | day, unmerged (86 parts) | day, optimized (19 parts) | month, unmerged (11 parts) | month, optimized (1 part) |
|---|---|---|---|---|
| (a) `count() WHERE mint = ?` | 368,640 / 45 / 45 | 155,648 / 19 / 19 (7.9 MiB) | 49,152 / 6 / 6 | **8,192 / 1 / 1 (424 KiB)** |
| (b) `mint = ? AND slot >= mid` | | 81,920 / 10 / 10 | | 8,192 / 1 / 1 |
| (c) tape `mint = ? ORDER BY slot DESC LIMIT 50` | | 155,648 / 19 / 19 | | 8,192 / 1 / 1 |
| (d) slot window, no mint (2,000 slots) | | **1,542,836 / 191 marks / 1 part, 14 ms** | | **25,764,679 / 3,155 of 4,906 marks / 1 part, 197 MiB, 104 ms** |
| (e) "today": `mint = ? AND block_time >= d1 − 1 d` | | 16,384 / 2 / 2 | | 8,192 / 1 / 1 |

Findings: (1) the read floor is **(number of parts whose primary-key range covers the mint) x 8,192 rows**, independent of the mint's own volume and age: a 1-day mint still opens all 19 day-parts; (2) month partitions are 19x cheaper on every mint-keyed shape, including the tape; (3) compression is identical (3.02 vs 3.05); (4) the slot-window shape is **17x worse** on month partitions (an `idx_slot` minmax cannot skip because every granule of a mint-sorted part spans the whole slot range), which is the measured reason `trades_recent` is mandatory in the target, not conditional as in PROP; (5) durations (3-20 ms) do not transfer (the copies fit the page cache); rows, marks and bytes do.

---

## 14. Merge / Part Review

- **Part creation is a fan-out product**: 37.5 k trades inserts/day x 6 tables (trades + 5 MV targets, `parallel_view_processing = 0` so they run sequentially and the trades insert p50 is 64 ms vs 1-3 ms for other tables) + ~20 small tables at 5 s each. Regression window 09-26 13:00 → 09-29 21:00 UTC: trades NewPart 740/h → ~3,150/h (170-320 rows per part) → ~850/h; all-pulse NewPart 294 k → 702 k/day → back; merge writes 156 → 426 GB/day. No alert exists on either signal.
- **Small single-partition RMTs are rewritten hundreds of times a day** (190-730x): ~72 GB/day of merge output for 0.25 GB inserted. It is CPU and inode churn, not disk saturation, and it drives the inactive-part count (4,110 inactive parts, `old_parts_lifetime` 480 s).
- **Mutations**: `txs_undecodable` ~6,700 ALTER UPDATE/day = 142 k MutatePart visits/day, 98 % of which touch nothing (`MutationUntouchedParts`); lightweight DELETEs on candles caused 562 k + 150 k MutatePart visits in 6.6 d. 0 pending mutations and 0 running merges at both samples: the system keeps up, at a cost.
- **Merge memory**: the "36 merge OOM aborts/day" of AUD are 36 aborts in one second (2026-09-29 20:41:18, 20.3 GiB vs the 18.63 GiB cap) and 0 on 4 of 7 days; query-level MEMORY_LIMIT_EXCEEDED is 87.5/day. Merge memory is not a chronic problem; the cap is.
- **Blob**: `prefer_not_to_merge = 1` means cold parts are frozen; the only compaction path is an explicit `OPTIMIZE ... PARTITION ... FINAL`, which the July runbook proved works despite the flag.
- **Force-merge**: `min_age_to_force_merge_seconds` is 0 everywhere; nothing collapses a closed day/month or a small table below the merge selector's natural floor (5-14 parts).

Targets (§30): closed partitions collapse to 1 part by `min_age_to_force_merge_on_partition_only`; small tables ≤ 3 parts by `min_age_to_force_merge_seconds = 300`; mutations 0; lightweight DELETE 0; parts/day ≈ 200 k at a 5 s cadence (§33.2).

---

## 15. Materialized View Review

| MV | Source → target | Insert amplification | Merge amp of target | Correctness | Failure / backfill / repair |
|---|---|---|---|---|---|
| `candles_1s_mv` | trades → candles_1s | 1 part per flush; p50 18 ms per fire (slowest link) | 14.2x | fold arithmetic verified against raw (counts/volumes 100 %, OHLC 100 % after the 09-29 18:00 formula) | 8 in-place `MODIFY QUERY` since 0009; formula patchwork in history; repair by DELETE + Null-table re-fold |
| `candles_1m_mv` | candles_1s → candles_1m (chain) | 1 part per flush | 5.2x (+ 29.7 k MutatePart/day from deletes) | 1 m == 1 s rolled up, 9,724/9,724 buckets | inherits 1 s formula; re-seed reads raw from Blob |
| `mint_price_summary_mv` | candles_1s → summary | 1 part per flush | **56x** (single partition) | covers only candles_1s history since 08-20 → "uncovered" fallback to raw (family 11) | retire (§30.5) |
| `mint_daily_mv` | trades (`block_time >= 2026-08-07`) → mint_daily | 1 part per flush | 12.4x | 15/15 sampled mints match raw on all 10 fields; 09-29 `sum(trades)` = 18,209,161 = raw exactly; folds physical duplicates faithfully | fee tier structurally closed (`fee_model_current = 0`); ordinal differs from candles (no `tx_index`) |
| `trader_pnl_daily_mv` | trades (`trader != ''`, `>= 2026-08-08`) → trader_pnl_daily | 1 part per flush | 13.5x | 5/5 sampled (mint, trader) pairs bit-exact on 8 fields (`correctness.md` §4) | 90 d TTL; no trader-first access path |
| `candles_1m_backfill_mv`, `mint_daily_backfill_mv` | Null tables | re-seed path: 208 + 87 INSERT SELECTs read 488 + 810 GB (69 + 121 GB from Azure) on 09-26 / 09-29 | | canonical Null-table backfill pattern, right | it re-derives from cold raw on the serving node |

MV dedup: AUD §D.1 says "no `insert_deduplication_token`; `deduplicate_blocks_in_dependent_materialized_views = 0`". The code says otherwise (`code-trace.md` A2): every live and old-lane trades/transfers INSERT sets `insert_deduplication_token = 'tb2:<sha256 of every persisted field>:<n>'`, `deduplicate_blocks_in_dependent_materialized_views = 1` and `query_id = st-indexer:trades:<token>` (`persistence/clickhouse.rs:7364-7437`, `:17233-17236`), and boot re-asserts `non_replicated_deduplication_window = 1000` on trades, transfers, candles_1s/1m, trader_pnl_daily, mint_daily. The mechanism is in place; its **token is a hash of the batch content**, so it only catches an exact re-send of the same sealed batch. A batch re-sealed after a restart (different row set) gets a new token and is folded again; the small-table inserters carry no token. `DuplicatedInsertedBlocks` = 38 in 35 days is consistent with that. The fix is a sequence-based token durable before the send (§33.1), not a new mechanism. `query_views_log`: 0 MV exceptions in 7 d.

Which MVs are justified: 1 s and 1 m candles (product reads them within seconds), `mint_daily` (lifetime counters), `trader_pnl_daily` (wallet/top-trader), `trades_recent` (slot-window readers). Not justified as insert-triggered MVs: `mint_price_summary` (derivable from `mint_daily`), coarser candle rungs (scheduled job from 1 m, §10.4).

---

## 16. Projection Review

Today: one projection, `creates.p_by_creator (SELECT creator, mint, block_time ORDER BY creator, mint)`, 247 MiB of the 1.17 GiB table (`storage-and-data.md` §2.2, §2.4). Migration 0036 (a mint/slot projection on `trades`) was never applied and is superseded.

Where a projection is the right tool (evidence-based):

| Need | Evidence | Projection or not |
|---|---|---|
| wallet PnL / trader history by `trader` | 3 families, 2,508 calls/day, 1.5-22.7 M rows/call, p95 2.5 s, 41 kills; today served by the 470 MiB `idx_trader` bloom on trades | **yes, on `trader_pnl_daily`**: `p_by_trader (SELECT * ORDER BY (trader, day, mint))`. Cost: +100 % of that table (~10 GiB), built inside the same parts so **zero extra parts per flush** (a second MV target would add 17 k parts/day). All columns are `SimpleAggregateFunction`, so the reader's `GROUP BY trader` re-sums correctly across unmerged rows. Then `idx_trader` on trades is dropped |
| `creates` paged by slot window (`creates FINAL WHERE block_time ... AND (slot, mint) > ...`, 7,195 calls, 4.16 M rows/call) | key is `mint`, filter is time/slot | **yes**: `p_by_slot (SELECT mint, slot, venue, block_time ORDER BY (slot, mint))`; and replace `FINAL` with `LIMIT 1 BY mint` |
| `creates` by creator (dev tokens, dev ratio: 2 full scans + join every 300 s) | `p_by_creator` exists but the two 20 k-calls/week shapes read 2.2-2.5 M rows each | keep; verify with `EXPLAIN` that the projection is chosen (the 0037 runbook predicts it is; the measured rows/call suggests the join side is not) |
| `trades` re-sorted by mint | 51.9 TB/day | **no**: a projection doubles 283 GiB and every merge; the base table must change (§13) |
| `token_card DISTINCT mint ... mint > ? LIMIT 2000` walk (9,364 calls, 225 MB each) | the key is `(chain, mint)` already | no projection; the caller should page on the key without `DISTINCT` (RMT + `LIMIT 1 BY` or `FINAL` on the page only) |
| coarse candles | | no: aggregate projections would fire on every insert like an MV; the scheduled 1 h rollup is cheaper |

Projection rules for this system: projections only on tables that are never the target of lightweight DELETE or `FINAL`-dependent reads (24.8 ignores projections under `FINAL` and `lightweight_mutation_projection_mode` rebuilds them on delete), i.e. on `trader_pnl_daily` and `creates` only.

---

## 17. Data Skipping Index Review

| Index | Size | Measured usefulness | Decision |
|---|---|---|---|
| `trades.idx_mint` bloom_filter(0.01) g4 | 56.5 MiB, 213 k marks | the only thing making `WHERE mint = ?` possible on the slot-first table; on a 1-day-old hot mint with a slot bound it skipped nothing (AUD §F.1 EXPLAIN, re-run in `storage-and-data.md` EXPLAIN section) | **drop with the re-sort** (redundant under a mint-first key; the 0092 record already drops it) |
| `trades.idx_trader` bloom_filter(0.01) g4 | **470.3 MiB**, 200 k marks, one bloom write per insert | admits ~1.5-22 M rows per wallet read; 470 MiB of marks pinned in the full 2 GiB mark cache | drop after `trader_pnl_daily.p_by_trader` exists; keep until then |
| `token_card.idx_name_ngram` ngrambf_v1(3, 4096, 2) g1 / `idx_symbol_lc` bloom g1; `creates.idx_symbol_lc` g4 / `idx_name_ngram` g4 | 9.0 / 2.1 / 2.3 / 0.5 MiB | search shapes (`C3 search 60 s`) not in the top 25 by bytes; selectivity **UNKNOWN** (needs `EXPLAIN indexes = 1` on the search SQL) | keep; measure before touching |
| `minmax` on `slot` for trades (PROP does not add one; TGT-09-18 proposed `idx_slot minmax`) | | on a mint-first part a granule holds one or a few mints whose slots span the whole day, so a minmax on `slot` cannot exclude granules (ft-1 measured: slot-window reads 223 k → 7.3 M rows with the index present) | **do not add**; slot-window readers get `trades_recent` (§32) |
| `set`/`bloom` on `signature` | | no reader filters by signature without a mint (Part 3 filter analysis: signature-only families = 0 calls) | no |
| skip indexes on state tables | | point lookups are key lookups; their cost is parts x granularity, not index selectivity | no; fix granularity and part count (§13.3) |

---

## 18. MergeTree Engine Review

| Table class | Engine today | Correct? | Change |
|---|---|---|---|
| `trades`, `transfers` | `ReplacingMergeTree(block_time)` | family right, **version column wrong**: `block_time` is identical for every copy of a key, so "last wins" is insertion-order luck; a re-decoded row (171 `(signature, event_index)` keys/day map to two mints, §19) cannot be expressed as "newer" | `ReplacingMergeTree(ingest_version, is_deleted)` with a monotonic writer version (PROP §4.1 is right) |
| candles, rollups | `AggregatingMergeTree` | right; `argMin/argMax` with an ordinal is the deterministic OHLC | keep; add `formula_version` to candle rungs |
| `mint_price_summary` | AMT keyed `mint`, single partition | right engine, wrong lineage: `ath_high` is `max(high)` over `candles_1s` **as folded**, so it covers only what candles_1s held since the MV was created (2026-08-20) — hence the "uncovered" fallback to raw (family 11) | fold from `candles_1m` (13 months) or derive at read from `mint_daily` (§30) |
| `holder_state` | RMT(ver), no partition, no TTL | engine right; hygiene wrong (22 % duplicates, 36 % zero-balance rows, +240 M rows/month) | `ReplacingMergeTree(ver, is_deleted)`, zero-balance TTL, weekly `OPTIMIZE ... FINAL`; **no hash partitioning** (§24 D6) |
| state tables (`creates`, `token_card`, `coverage`, ...) | RMT(version) | right; readers correctly use `LIMIT 1 BY` / `argMax(..., ver)` | keep; fix granularity/parts |
| `txs_undecodable` | RMT + `ALTER UPDATE` claim lock (5,990 mutations/day, 1,170 inactive parts) | wrong tool: a mutation is a table rewrite, not a lock | append-only claim ledger (RMT(claimed_at), `LIMIT 1 BY`) or Redis `SET NX` |
| `watermark` (6 rows), ledgers | RMT with 16 k single-row inserts/day | a heartbeat as a MergeTree insert (114 inactive parts for 6 rows) | Redis, or one insert per 30 s |
| `ops.*` | MergeTree, month partitions, 400 d TTL | fine | keep |
| `Merge` engine (PROP §4.3 reader view) | not used today | valid engine; PROP relies on it for the hot/cold split. `FINAL` through `Merge` is supported by `StorageMerge` (source-level fact, not in the doc page) but **must be verified on 24.8 in Phase 0** together with predicate push-down and `optimize_read_in_order` through the view (§41) | only if the two-table design is chosen (§24 D2: it is not, for the production target) |
| `SummingMergeTree`, `CollapsingMergeTree`, `Buffer`, `Distributed`, `Replicated*` | not used | Summing: no (AMT covers it); Collapsing: no (AMT states cannot subtract; RMT+is_deleted covers raw rows); Buffer: no (loses data on crash and does not reduce parts per flush below the buffer flush rate); Distributed: no until a second Solana-scale chain; Replicated*: milestone B (§28) | |

ReplacingMergeTree is used as a uniqueness substitute in exactly one place where it is not one: the MV fan-out happens on the **inserted block**, before any merge, so a duplicate raw row (0.16 %/day, Part 4c) or a replayed block is folded into every AMT target permanently. That is an ingestion-contract defect (§8), not an engine choice.

---

## 19. Data Correctness Review

Method: derived tables recomputed from raw with the exact MV bodies on bounded windows; ledgers read in full (`correctness.md`, 15 checks, every SQL recorded).

| # | Check | Verdict | Headline |
|---|---|---|---|
| 1 | `candles_1m` vs `candles_1s` (20 mints, 9,724 buckets, 09-29) | MATCH | 0 missing, 0 diffs beyond 1e-15 float noise |
| 2 | candles vs raw (7 windows, 37,666 rows) | counts/volumes MATCH; **OHLC MISMATCH for history folded before 09-29 18:00 UTC** | formula patchwork, not data loss (§10.2) |
| 3 | `mint_daily` vs raw (15 mints, 09-28) | MATCH 15/15 x 10 fields | folds physical duplicates faithfully |
| 4 | `trader_pnl_daily` vs raw (5 pairs, 09-28) | MATCH 5/5 x 8 fields, bit-exact | |
| 5 | `mint_price_summary` ATH vs candles vs raw (10 mints) | MATCH; 0 of 86,883 traded mints without a row; 295,114 mints seeded back to 08-08 | the raw print above ATH is a non-main-pool row, excluded by design |
| 6 | duplicates 09-28/29 | **0 exact-key duplicates**; 210 same-signature / different-slot pairs in 6 episodes (5.5 ppm) | fork re-lands; both copies folded downstream; the SOL amount differs in most |
| 7 | phantom/fork ledgers | **MISMATCH** | `phantom_finalized`: 3,763 slots open since 09-10, never closed; named phantom signatures still in `trades` 16.5 h after the block; `trade_key_breaks.fork_reinclusion`: the writer keeps the fork-slot copy (`kept = 1`) and rejects the confirmed one, which lands anyway ~1.5 h later via a heal; `key_collision` silently drops ~3,000 rows/day (second leg of a tx sharing `(signature, event_index)` on another mint), verified absent |
| 8 | missing slots 09-29 | MATCH | 322,417 slots with trades = 99.9 % of the span; largest gap 8 slots; 0 expected slots without rows; 0.014 % rows short vs `slot_expected` |
| 9 | late data 09-29 | MATCH (tail) | p50 3.1 s, p99.9 11.2 s; 0.062 % > 1 h (11,255 rows, from 4 writer restarts and heals); max 12.9 h; 0 rows ≥ 2 days |
| 10 | decimals / prices / unpriced | structurally MATCH, with observations | 0 non-finite prices; **75 % of rows carry no parser price** (candles depend on the reserve back-calculation); 636 rows/day with a > 1000x pre/post swing; 3.0 % rows `token_decimals_known = 0`; SOL quote stored as `''`; `trades_unpriced` routing 99.99 % exclusive of `trades` |
| 11 | `holder_state` vs `holder_book_meta` vs `holder_snapshots` | **MISMATCH** | `holders_est = 0` on 99.55 % of `holder_book_meta` mints; for 5 hot mints the three sources give 6,260 / 3,887 / 185, 10,368 / 0 / 5,192, ...; `holder_state` 2-5 d stale for 2 of 5 mints trading 10 k/h; 58.1 M of 162.2 M rows are zero-balance |
| 12 | candle gaps + ledgers | gaps MATCH (6,667 buckets, 0 missing); **ledgers MISMATCH** | `candle_repair_queue` 13,078 queued (99 % never attempted), 1,479 failed, 85 done; `candle_day_trust` and `candles_1m_backfill_ledger` end 2026-08-26, `mint_daily_backfill_ledger` ends 08-13: no candle day since 08-26 is trusted or seeded; `mint_daily_confirmed` recorded 22.9-39.4 % exact-duplicate rows/day in `trades` for 08-01..08-10 (91.5 M surplus rows) as of 09-19 — whether those cold partitions were ever deduplicated is UNKNOWN (not read) |
| 13 | transfers vs trades | **MISMATCH volume** | transfers 15 M/day → ~25 k/day for 08-26..09-26 (09-07 absent), ~4.5 M/day since 09-28 (30 % of the old rate); heal writers still insert into cold August partitions (08-25: 321 parts) |
| 14 | card/coverage/holder freshness (10 mints traded in the last hour) | 10/10 present; 1 of 10 stale | one mint trading 10 k/h has `coverage` 68 h and `holder_book_meta` 70 h old; `holders_est = 0` on 4 of 10 |
| 15 | `quote_price_log` | MATCH | SOL/USD < 1 min old; table starts 09-26 |

**What this means for the architecture.** The fold chain (1 s → 1 m → summary; trades → mint_daily → trader_pnl) is arithmetically faithful to the physical rows. Every defect is upstream of ClickHouse's aggregation: (1) which rows reach `trades` (fork copies, key collisions, the transfers writer), (2) how the formula history is versioned, and (3) the ledgers that were supposed to close the loop and never do. A storage redesign that does not change (1) and (3) will faithfully aggregate the same defects faster. That is why the ingestion contract (§33) gates on Confirmed, why every derived table carries a formula version, and why the ledgers become a slot ledger with a closing path.

---

## 20. Backfill / Repair Review

### 20.1 Producers writing into serving tables today (`code-trace.md` C; `sections/A-ingestion.md`)

Eleven writers share the live writer and the same serving tables: live lane, restart replay, chain catch-up, gap heal (small/large), J1 slot-audit re-ingest, history walk, history heal, seven-day backfill, cohort backfill, transfers backfill, quarantine replay / unpriced re-price. Safeguards: a 400 k-key `RecentTradeKeys` door for in-batch and recently committed copies, a committed-frontier probe (5 s per attempt, 12 s wall, **fails open**: the batch is inserted unfiltered and the cells are sent to rollup repair, `clickhouse.rs:2373-2530`), an old-partition probe (15 s, fails open), shed after 10 sealed failures to `shed_ranges` (old lane only; the live lane drops exhausted batches from RAM), and a content-hash `insert_deduplication_token` on trades/transfers inserts (AUD's "no token" and "`retain_first_keys`" are both wrong: the first exists, the second does not, `code-trace.md` A2). Measured consequences: on 12 of the 16 days 09-09..09-24, 330-526 k rows (1.7-3.2 % of the day) were written the following day; on 09-26 one backfill wrote ~277 k rows into 19 partitions 09-01..09-22 (`storage-and-data.md` §4.4); both patterns stopped after the 09-25 13:12 deploy. `ingest_breaks` holds 144,364 open `slot_missing_rows` keys (13.3 M expected vs 13.0 M landed, 2.4 % short) growing ~21 k/day, 3,763 open `phantom_finalized`, 960 open `recount_delta` (18.4 M vs 12.0 M); nothing closes them.

### 20.2 Repair mechanisms today

| Mechanism | Where | Cost measured | Verdict |
|---|---|---|---|
| lightweight `DELETE ... WHERE mint IN (...)` on candles_1s/1m + Null-table re-fold from `trades` | candle repair queue | 0-748 deletes/day at 3.5-10 s each; 562 k + 150 k MutatePart visits in 6.6 d; re-seed INSERT SELECTs read 488 + 810 GB (69 + 121 GB from Azure) on the two heavy days | replace with `REPLACE PARTITION` from a scratch rebuild (§34) |
| `ALTER TABLE txs_undecodable UPDATE ... SETTINGS mutations_sync` as a claim lock | undecodable redrive | ~6,700/day, 142 k part visits/day, 98 % untouched | replace with an insert-only claim ledger |
| `DROP PARTITION` + re-insert on candles_1m | year re-seed (seed_version 3) | 668 drops in 7 d; reads Blob | stop; rebuild from local hot data only, by partition swap |
| per-cell rollup repair (`rollup_repair.rs`, 60 cells/h), fold-confirm, gate observer every 270 s, trust verifier every 30 s while unjudged | mint_daily correctness | `rollup_answer_total`: ok 716,926 / gate_closed 314,865 / zero_flag_off 204,702 in 7 d (`infra.md` §4): **42 % of rollup answers are refused** and fall back to raw | the machinery exists because the rollup could be wrong by construction (duplicates, phantoms, restart double-folds). With token dedup + confirmed gating the rollup is right by construction; keep a parity check, retire the gate as the default path |
| J7 recount (1 random hour/day, phantom check on 300 slots) | fork detection | records only; 25,510 phantom rows and 1.56 M missing rows counted in 7 d (`infra.md` §4) | replace with the slot ledger fed by the stream's slot status (§33) |

### 20.3 What the proposal gets right and wrong here

PROP §7 (partition-level `REPLACE PARTITION` from `pulse_repair.*`, finest rung first, logged in `ops.ch_repair_log`) is the right primitive. Two disagreements: PROP keeps the gate/ledger machinery "for day-level parity" and repairs phantoms after the fact with tombstones; the evidence (§19 #7, #12) is that after-the-fact machinery never closes on this system, so the design must prevent the phantom rather than repair it (§33), and the machinery must be retired in the same phase that makes inserts idempotent, or it will keep refusing 42 % of rollup answers.

---

## 21. Reliability / Failure Review

What happens today, from code and measurements (`code-trace.md` A2/G; `infra.md`):

| Event | Today | Target |
|---|---|---|
| indexer restart / deploy (RollingUpdate with shadow-standby handover, no preStop, grace 60 s vs the 120 s the code assumes; 4 writer epochs on 09-29 alone; 48 pods in 30 d) | events queued in the 100 k channel at stop are abandoned uncounted (`clickhouse.rs:18152-18156`); a full channel drops rows (5.70 M rows dropped and 438,684 saturation events in 7 d by the indexer's own metrics) and the gap healer re-fetches from chain; the restart replay re-inserts with a new content-hash token and double-folds MVs (F-041); 0.062 % of a day's rows arrive > 1 h late | preStop drain + durable cursors + sequence tokens: 0 rows lost, 0 double folds; grace ≥ drain budget; readiness on cursor load |
| ClickHouse restart | pod has 0 restarts in 35 d; no backup; a restart with the 1,144 detached directories is a 2-3 min reload; the indexer buffers in memory only (100 k-event channel ≈ 25 s of trades) then drops | spill-to-disk queue (2 GiB ≈ 1 h), replay with tokens |
| ClickHouse node loss / PVC loss | **no backup exists** (0 vaults, no `ch-backups` container, sidecar undeployed, last snapshots 2026-07-27 (128 GiB) and 06-15); RPO = 65 days for hot data, **infinite for Blob cold data** (no copy anywhere) | nightly `clickhouse-backup` to Blob + weekly disk snapshot; RPO 24 h, restore drill quarterly; milestone B replica for RTO minutes |
| disk full | P20 at 50 %, +4.3-4.8 GB/day; `move_factor 0.1` starts evicting to Blob in ~45 days (2026-11-14); a full disk with `prefer_not_to_merge` cold parts is the July deadlock | P30 now; alerts at 70/80 %; no eviction path to lose |
| Blob unavailable | cold reads fail (NetworkError already 2.4-3.1 % of requests); TTL moves stall; hot unaffected | not in the serving path; backups retry |
| network partition indexer ↔ ClickHouse | SOCKET_TIMEOUT (7,122 since restart); after 3 retries rows are shed to `shed_ranges` | spill queue + tokens |
| memory | `MemoryTracking` max 18.99 GB = 95 % of the 20 GB cap; 87.5 query-level OOM kills/day; one merge-abort burst (36 in one second on 09-29 20:41) | cap 24 GB with the pod at 28 Gi; interactive 1.5 GB / background 400 MB per query enforced by user, not by per-query SETTINGS |
| AKS surge/drain | the chpoole4 node was cordoned 8 times (3.8 h) between 09-06 and 09-16; the pod never moved (PDB `minAvailable 1`), 9 orphaned surge OS disks are billed; cluster and 8/9 pools in `provisioningState: Failed` | PDB stays until the replica exists; then node-image upgrades drain safely |
| duplicate ingestion | byte-identical block dedup fires 38 times in 35 d; every other replay is folded twice | tokens + MV dedup |
| consistency guarantee readers can rely on | none stated: readers use `FINAL`/`LIMIT 1 BY` ad hoc; rollups are trusted only through the gate | raw: one visible row per key after `LIMIT 1 BY` with `is_deleted = 0`; derived: exact fold of confirmed rows with a `formula_version`; repair by partition swap logged in `ops.ch_repair_log` |

---

## 22. Multi-Chain Review

Evidence about the future is thin by nature; what is measurable today:

- Solana volume: 17-20 M trades/day into `trades` (Part 4 rows/day), 6-8 M candle_1s rows/day, ~90 k traded mints/day; the whole server runs at ~1.1-1.4 cores average and is disk-bound, not CPU-bound (§11).
- The schema already carries `chain` on `token_card` (`LowCardinality(String) DEFAULT 'solana'`, key `(chain, mint)`) and `trades_unpriced` (`chain DEFAULT 'solana'`), but not on `trades`, `transfers`, candles or rollups (`storage-and-data.md` §2.5).
- A Robinhood/EVM lane was prototyped on ft-1 (memory: `robinhood-evm-lane-ft1`, PR st#1999) with per-chain event decoding into the same table shapes; volume expectations for EVM DEX trades are 1-5 M/day per chain (AUD §H), i.e. 5-25 % of Solana each. **UNKNOWN**: product timeline and which chains.

Options weighed against those facts:

| Option | Assessment |
|---|---|
| One cluster, one database, `chain` as first key/partition column in every fact table | rejected: it changes the sort key of the biggest table for a column with 1 value today, doubles every reader's predicate, and couples Solana's retention/repair windows to every other chain's |
| One cluster, **one database per chain** (`pulse` stays Solana; `pulse_base`, ... created from the same DDL templates with the chain name substituted), cross-chain reads via `Merge('^pulse_', 'trades$')` views where a product screen needs them | **recommended first step**: zero change to Solana, identical DDL and jobs per chain, per-chain retention and repair, per-chain writer, one Keeper/replica setup shared; a chain that outgrows the node moves its database to its own node (or shard) without touching the others |
| Per-chain clusters | only when a chain's volume or availability requirement differs materially (Solana-scale); cost is a full node pair + Keeper per chain |
| Sharding by chain with `Distributed` tables | the mechanism for Option C (§27); not before a second Solana-scale chain, because Distributed adds a second failure domain and cross-shard queries are only as fast as the slowest shard |
| Sharding by mint hash | rejected outright: every product read is single-mint; a mint must live on one node |

Shared canonical schema: the row shape of `trades` (mint, slot/block number, sig_hash, event_index, trader, side, quote leg, token leg, decimals provenance, pool, prices, fees, ingest_version, is_deleted) is chain-neutral if `slot` is read as "block ordinal" and `signature` as "tx hash"; the venue/ix vocabulary is per chain. Chain-specific columns (EVM `log_index`, gas) go in per-chain tables, not in the shared shape.

---

## 23. Existing Proposal — What Is Correct

Each item below is a PROP decision that this review's measurements support. They should be kept.

| # | PROP decision | Supporting evidence (this review) |
|---|---|---|
| R1 | Sort every fact table by `mint` first; key `(mint, slot, sig_hash, event_index)`; `signature` out of the key | 94.8 % of trades calls and 98.8 % of trades bytes (57.3 TB/day) filter by mint; bounds alone cannot help because the bounded counter shape still reads 8.7 M rows/call and 269 parts when it dies; ft-1 A/B 14-250x fewer rows, −38.5 % size; no family filters by `signature` without a mint |
| R2 | `ReplacingMergeTree(ingest_version, is_deleted)` with a monotonic writer version | 171 two-mint keys/day; 210 fork re-lands in 2 days; RMT(block_time) cannot order versions |
| R3 | Rollups (`mint_daily`, `trader_pnl_daily`) as the authoritative answer for counters, fees, exec-fee, bounds, priced counts; raw only for the tape, bounded probes and repair | `mint_daily` folds match raw 15/15 x 10 fields and `sum(trades)` on 09-29 equals the raw count exactly; the bounded `min/max slot` shape reads 221 rows in 4 ms against 16.5 M rows unbounded; the counter family is 35 % of SELECT CPU |
| R4 | Idempotent inserts: a deterministic `insert_deduplication_token` per chunk (durable sequence, not a content hash) + `deduplicate_blocks_in_dependent_materialized_views = 1` + `non_replicated_deduplication_window` on every MV target, including the small-table inserters | the live lane already sends a content-hash token with MV dedup on (`clickhouse.rs:7364-7437`; AUD says it does not); it fired 38 times in 35 days because a re-sealed batch has a new hash; restart replays double-fold (F-041) |
| R5 | Flush contract (size-or-age), enforced by a boot assertion and an alert | the 09-26 13:00 → 09-29 21:00 cadence regression (740 → 3,150 trades parts/h, all-pulse parts 294 k → 702 k/day, merge writes 156 → 426 GB/day) ran 3.3 days with no alert |
| R6 | No mutations on serving tables: claim ledger instead of `ALTER UPDATE`; partition swap instead of lightweight `DELETE` | 6,700 ALTER UPDATE/day = 142 k part visits, 98 % untouched; deletes at 3.5-10 s each with 700 k MutatePart visits/week; 1,170 inactive parts on a 7 MiB table |
| R7 | Small tables at `index_granularity` 512-1024 with forced merges; the indexer's 220 k/day coverage and 124 k/day creates lookups served from its own cache | 1.02 M point lookups/day (69 % of all SELECTs) read 8.5-157 k rows each for ≤ 1 row; parts/call 5-41 |
| R8 | `trader_pnl_daily.p_by_trader` projection replaces `idx_trader` | 470 MiB bloom; the only wallet shape reads 9 M rows/call |
| R9 | `creates.p_by_slot` + `LIMIT 1 BY` instead of `FINAL` | creates FINAL page 7,195 calls/day, 4.16 M rows/call, 2.08 TB = 60 % of creates bytes |
| R10 | Users bound to `st_interactive` / `st_background` / `st_writer`, `cancel_http_readonly_queries_on_client_close = 1`, `<min>` constraints on `default` | one plaintext user for everything; st-api sends no limits; profiles inert since 08-02 |
| R11 | Backups before any DDL; Blob soft-delete and versioning on | 0 vaults, no `ch-backups`, sidecar undeployed, RPO 65 d hot / infinite cold |
| R12 | Fix the Code-164 caller and the `CANNOT_PARSE_INPUT` insert; stop the Blob re-seed; turn off `processors_profile_log`; drop the 1,144 detached directories | 8,506 Code 164 in 7 d (5,051 in 14 h: a walker step failing 100 %); 9,073 parse errors since restart; 2.88 GiB of profile log nobody reads |
| R13 | `REPLACE PARTITION` from a scratch database as the repair primitive, finest rung first, logged | §20 |
| R14 | Month partitions for cold data; one part per closed partition | EXPLAIN (7): cost = parts touched; 1,067 of 1,365 Blob parts < 10 MiB |
| R15 | Replica + Keeper only when read availability becomes a product requirement; no sharding before a second chain; shard by chain, never by mint | CPU 1.43 avg / 2.28 p95; every product read is single-mint |
| R16 | Observability contract (flush reason, parts rate, dedup outcome, phantoms, repair units, timeouts per shape) with alerts | §37 |
| R17 | Keep `AggregatingMergeTree` with `argMin/argMax` ordinals for candles and rollups; no SummingMergeTree | §18 |

---

## 24. Existing Proposal — What I Disagree With

Format per the brief. Confidence: **high** = measured on prod or ft-1; **medium** = arithmetic from measured inputs; **low** = judgement.

### D1. The two-table hot/cold split on Blob (PROP §2, §4.1-4.3, §6)

- **Existing proposal:** `trades_hot` (60 d, day partitions, local) + `trades_cold` (13 mo, month partitions, Blob-only) + `trades_cold_staging` + `pulse.trades = Merge(...)` + a nightly copy/verify/attach/drop job + an old-partition writer lane into staging.
- **Evidence:** Blob's benefit is $3.2/month of storage (188.8 GB) against $22/month of read operations; after the re-sort the only Blob readers are history walks and cohort probes (§7, §36); Blob returned NetworkError on 3.09 % of 51.4 M requests in 30 d (2.35 % in 7 d, peak 2,848/h); 75.6 % of Blob egress is inside killed queries; the 45 GiB cache on the saturated P20 admits ~22 GB in 7 days (the background lane bypasses it) and serves the interactive lane that never reads Blob; P30 costs +$68/month, PSSD v2 1 TiB +$32 (`infra.md` §8).
- **Problem:** the design adds three tables, a nightly job with a verify step, a `Merge` view whose `FINAL`/read-in-order semantics on 24.8 are unproven, a late-row path into an attached month, and keeps every Blob failure mode inside the serving path, to save roughly one disk step.
- **Why it may fail:** a late row for an attached month creates a second part that `prefer_not_to_merge`-style freezing would leave forever (PROP accepts a quarterly `OPTIMIZE`); a copy job that lags leaves days in three places; a Blob outage still takes down every history walk and cohort probe. **Measured on ft-1 (25.3, T3):** `FINAL` through a `Merge` view is accepted but applied per member only (a key present in hot and cold is returned twice; an `is_deleted = 1` tombstone in one member does not remove the older row in the other, and per-member `FINAL` strips the tombstone before any `argMax` can see it), and **read-in-order is not used through `Merge`** (the tape's `ORDER BY slot DESC LIMIT n` reads every part and sorts, while the same query on the member reads in order). Partition and primary-key pruning do push down. So PROP's reader view silently changes the semantics of `FINAL`, `is_deleted` and the tape.
- **Alternative:** one `pulse.trades`, month partitions, single local tier (P30 now, 2 TiB by month 9-12), 13-month TTL by part, Parquet archive on Blob for anything older, Blob for backups (§30.1, §35).
- **Expected impact:** same read floor for hot reads; ≤ 13 parts for a lifetime read (vs 60 hot day-parts + 13 cold); zero Blob GETs in the serving path; −3 tables, −1 job, −1 lane; +$68/month now, +$125-200/month at 2 TiB.
- **Confidence:** high on the measurements, medium on the cost trade-off (a product decision on retention changes it).

### D2. Day partitions on the hot table (PROP §4.1)

- **Existing proposal:** `trades_hot PARTITION BY toYYYYMMDD(block_time)`, 60 partitions.
- **Evidence:** on a mint-first key a single-mint read costs one granule per part that holds the mint; today's mint-first `transfers` (day partitions) opens 1,569 of 2,036 parts for one 54-day mint (8.45 M rows, 553 ms) and 868 parts for a small mint (7.0 M rows for 6,485 result rows); ft-1 (one part per day partition) measured 16-19 parts ≈ 110 k rows per single-mint read.
- **Problem:** the hot floor for an unbounded mint read is ~60 parts x 8,192 = ~500 k rows even when perfectly compacted; PROP's own read mapping sends the tape, buyers, first-N and current-day reads there.
- **Alternative:** month partitions with `min_age_to_force_merge_on_partition_only` (closed months → 1 part); the open month stays at 10-30 parts under the merge selector; `trades_recent` serves the day/slot-window readers (§30.2).
- **Expected impact:** lifetime read floor ~13-15 granules (≈ 120 k rows) instead of ~500 k; a 60-day mint 2-3 parts instead of 60. **Measured on ft-1 (T1, §13.4):** 19 optimized day-parts cost 155,648 rows / 19 marks per single-mint read; the same data in one month-part costs 8,192 / 1 (19x), for every tier of mint age, tape included; the price is the slot-window shape (17x worse), which `trades_recent` pays.
- **Confidence:** high (EXPLAIN (7), runbook §5.1, ft-1 T1), medium on the open-month part count.

### D3. The 1 s → 1 m → 5 m → 15 m → 1 h MV chain (PROP §4.5)

- **Existing proposal:** five insert-triggered AMT rungs chained by MVs.
- **Evidence:** the 1 s → 1 m chain already exists (dependency graph) and AUD/PROP describe it as new; read-time folds from 1 m cost ≤ 15 (5 m) / ≤ 60 (1 h) rows per bar; the 1 s chart today costs 20 k rows / 27 ms p95, i.e. read-time folding is not the bottleneck, part count is (1 m chart: 100 parts / 664 k rows because of 366 day partitions).
- **Problem:** three more MV targets = three more parts per flush (≈ 52 k parts/day at 5 s) for bars that are cheap to fold at read; a 1 s repair must be re-cascaded through four rungs.
- **Alternative:** keep 1 s and 1 m (month partitions on 1 m); add `candles_1h` as a 5-minute scheduled `ReplacingMergeTree` rollup from 1 m (288 parts/day, idempotent, rebuildable); fold everything else at read (§10.5).
- **Expected impact:** −52 k parts/day vs PROP; 1 m chart 664 k → ~1-2 k rows/call; 1-day chart 432 k (from 1 m) → 7 k rows (from 1 h).
- **Confidence:** high on part arithmetic and chart cost; medium on the 5-minute staleness of the 1 h rung being acceptable (the 60-minute bars of the current hour come from the 1 m fold, so no bar is ever more than one flush stale).

### D4. The part-count and merge-write targets (PROP §10 / AUD §M.3, §T: "< 60 k parts/day", "< 40 GiB merge writes")

- **Evidence:** parts/day = flushes x (1 + MV targets). PROP's fan-out at a 5 s cadence is trades + candles_1s + 1m + 5m + 15m + 1h + mint_daily + trader_pnl_daily + mint_price_summary = 9 parts per flush x 17,280 = 155 k/day from trades alone, before transfers, holder_state and ~20 state tables. Measured merge amplification is 6.7x on trades and 5-14x on AMT targets with day partitions, i.e. inherent LSM cost, not misconfiguration; small-table amplification (190-730x) is bytes-trivial (72 GB/day for 0.25 GB inserted).
- **Problem:** the targets are unreachable under the proposal's own design, so the validation gate (§T) would fail on day one or be waived.
- **Alternative:** state the arithmetic: ≈ 200 k parts/day at 5 s with this review's fan-out (6 per flush), ≈ 150 k at 10 s; merge writes ≈ 90 GB/day; steady-state active parts < 3,000 (§38.3).
- **Confidence:** high (arithmetic on measured inputs).

### D5. Phantoms judged after the fact and repaired by tombstone + partition rebuild (PROP §3, §5 "Forks", §7)

- **Existing proposal:** keep Processed; a finalized replay judges every slot within ~3 min; forked rows get `is_deleted` tombstones; affected candle/rollup cells are queued for partition-level repair.
- **Evidence:** the indexer never receives slot-status frames (no `slots` filter, `laser.rs:1913-1966`); J7 judges 300 slots of one random hour per day and can only record (`recount.rs:148`); 3,763 `phantom_finalized` slots are open since 09-10 and nothing has ever closed one; the writer keeps the fork copy and rejects the confirmed one (`trade_key_breaks.fork_reinclusion`, `kept = 1`), which lands ~1.5 h later anyway; 210 fork pairs in two days are both folded into every AMT target; the candle repair queue has 13,078 entries, 99 % never attempted.
- **Problem:** AMT states cannot subtract, so every phantom that reaches an MV forces a partition rebuild (a month of `mint_daily` = 550 M raw rows re-read for one wrong cell); PROP admits single cells are "patched in Redis" meanwhile. The judge-then-repair loop is exactly the loop that has never closed on this system.
- **Alternative:** gate the ClickHouse live lane on the stream's own Confirmed slot status (add the `slots` filter; buffer per slot; drop skipped slots before the INSERT; fail-open after 30 s with `lane = 'unconfirmed'`); keep Processed for Redis/WS. Tombstones remain for the residual (unconfirmed-lane rows judged later) (§33.1).
- **Expected impact:** phantom rows in `trades` and in every derived table ≈ 0 by construction; the repair queue carries formula changes only; candles/rollups lag the tape by the confirmation delay (typically 1-2 s on Solana; **UNKNOWN on this stream until measured**, §37).
- **Confidence:** high on the diagnosis; medium on the latency cost until the metric exists.

### D6. `holder_state PARTITION BY cityHash64(mint) % 32` (PROP §4.7)

- **Evidence:** holder_state inserts average 2,228 rows over many mints (17,566 inserts/day covering ~55 k mints/day); `max_partitions_per_insert_block = 100`.
- **Problem:** every flush would write up to 32 parts (one per partition touched): ~560 k parts/day for one table, more than the whole server creates today. **Measured on ft-1 (T4):** one 2,000-row block over 500 mints into `PARTITION BY cityHash64(mint) % 32` produced 32 parts (28-108 rows each); the `% 1` control produced 1. The `mint IN (...)` reads (2,842/day) gain nothing from partitions on a mint-keyed table.
- **Alternative:** `PARTITION BY tuple()`, `ReplacingMergeTree(ver, is_deleted)`, zero-balance TTL, weekly `OPTIMIZE FINAL` (8.7 GiB) (§30.6).
- **Confidence:** high.

### D7. `mint_price_summary` kept as a sixth MV target (PROP §4.6)

- **Evidence:** it is 1 part per flush with 56x merge amplification (single partition); it is fed from `candles_1s` so it "covers" only what 1 s held since 08-20 (295,114 mints were back-seeded); its reads (40 k/day) are `max(ath_high), min(first_ts)` per mint.
- **Alternative:** `mint_daily.high_price` (max state) with no TTL on `mint_daily`; ATH = `max(high_price)` over ≤ 400 rows per mint (one or two granules at granularity 1,024).
- **Expected impact:** −17 k parts/day, −13.6 GB/day merge writes, no "uncovered" fallback.
- **Confidence:** high.

### D8. `FixedString(32/64)` re-encoding as part of the trades rebuild (PROP §3)

- **Evidence:** every reader (st-api, st-indexer, st-ai, ops MCP, Grafana, the FE via API) exchanges base58 strings; `signature` is 50.6 % of the table and `trader` 19.3 % at ratio 1.02 / 1.35 today; ZSTD under the mint sort gives 1.36x / 2.86x on ft-1 without any encoding change.
- **Problem:** coupling a boundary-encoding change across five services to the one migration that already needs a 6-8 h copy and a writer pause multiplies the blast radius of Phase 3.
- **Alternative:** ZSTD(1) now (PROP hedges the same way); FixedString in a later, separate rebuild if the ~27 % on two columns is still worth it after month partitions and codecs.
- **Confidence:** medium (judgement on risk).

### D9. Bounding as a first-phase lever (PROP §11 phase 1 / AUD §F.3 "bound the raw fallback")

- **Evidence:** 70.1 % of mint-filtered trades bytes are already bounded; the fully bounded counter shape reads 8.7 M rows/call and is killed 12.5 % of the time at 280 parts per killed call.
- **Problem:** bounds shrink the candidate day range, not the granules per day; on the slot-first key every day partition still contributes what the bloom admits.
- **Alternative:** phase 1 = rollup coverage (fee tier, exec-fee, priced counts, bounds from `mint_daily`) so the shape is not issued; the layout fix (phase 3) is what makes the remaining raw reads cheap.
- **Confidence:** high.

### D10. The latency plateau attribution and the resulting priority of delete removal (AUD §E.4)

- **Evidence:** the 09-28/29 p95 plateau (432-791 ms) started and ended with a query-text swap in the counter/exec-fee families and was insensitive to deletes and mutations (§6.1).
- **Problem:** removing deletes is still right (mutations, part churn), but it will not move interactive p95; a plan that expects it to will misread its own validation.
- **Confidence:** high.

### D11. Gate/ledger machinery kept as the default correctness path (PROP §4.6 "the gate/ledger machinery ... is kept")

- **Evidence:** 42 % of rollup answers in 7 d were refused (`gate_closed` 314,865 + `zero_flag_off` 204,702 of 1.24 M) and fell to raw; the ledgers that should close the loop (trust, backfill, phantom, recount, parity) have never closed a row or end on 08-26.
- **Alternative:** make the rollup right by construction (tokens + confirmed gating + versioned formulas) and reduce the machinery to a parity check with an alert.
- **Confidence:** medium-high.

### D12. Replica as milestone B "when read availability becomes a product requirement" with no trigger (PROP §2.2)

- **Evidence:** the ClickHouse pod cannot be moved (PDB, single node pool, 8 cordons in 10 days with 9 orphaned surge disks; cluster `provisioningState: Failed`); every node-image upgrade is blocked by ClickHouse; there is no backup.
- **Problem:** "when a product needs it" never arrives as an event; the operational trigger is already here.
- **Alternative:** the trigger is the first successful restore drill: as soon as backups exist and Phase 3 is done, add Keeper + replica (≈ $331/month) so the writer can be drained, upgraded and restored without a maintenance window.
- **Confidence:** medium (cost judgement).

### D13. Minor: `lane` column on the trades row (PROP §4.1) is right and I keep it; PROP's `mint_daily` TTL 13 months is wrong (ATH and first-trade are lifetime questions) — no TTL (§30.5). PROP's `slot_ledger PARTITION BY intDiv(slot, 1000000)` is fine but 2 M per partition halves the partition count for the same effect.

---

## 25. Architecture Option A — Conservative

Minimal physical change: the current node, the current tiering, the shape fixed.

```
 st-indexerd ──5 s / 20k batches, tokens, MV dedup, Confirmed gate──▶ clickhouse-0 (E4ps_v6, P20 512 GiB)
   pulse.trades  RMT(ingest_version, is_deleted)  PARTITION day  ORDER BY (mint, slot, sig_hash, event_index)  TTL 60 d → volume cold (Blob)
       + pre-move compaction job (OPTIMIZE PARTITION FINAL the day before it crosses the TTL) so Blob receives 1-2 parts per day
   trades_recent (0093)  ·  candles_1s → candles_1m (month partitions)  ·  mint_daily (+fee/exec/priced/high states, no TTL)  ·  trader_pnl_daily (+p_by_trader)
   state tables at granularity 512/1024 with forced merges  ·  claim ledger instead of mutations  ·  partition-swap repair
   backups: sidecar nightly to ch-backups + weekly snapshot; Blob soft-delete + versioning
```

| Aspect | Option A |
|---|---|
| Tables / engines | same names; `trades` rebuilt via copy + `EXCHANGE`/`RENAME` (0092 runbook); RMT(ingest_version, is_deleted) |
| ORDER BY / PARTITION | `(mint, slot, sig_hash, event_index)`; day partitions hot, day partitions cold compacted to 1-2 parts |
| Storage | `hot_cold` kept; Blob for > 60 d; 45 GiB cache kept but restricted to the interactive lane |
| Ingestion | §33 contract in full (tokens, MV dedup, cadence, Confirmed gate, spill) |
| Candles | 1 s, 1 m (month), 1 h scheduled; read-time folds |
| Replication | none; backups only |
| Backfill / repair | partition swap; slot ledger |
| Observability | §37 |
| Cost | ≈ $350/month (Blob GETs −95 %) |
| Failure modes | node/PVC loss = restore from backup (hours); Blob outage = history walks fail; disk-full risk stays (P20, 45-day eviction line) until cold moves resume compacted |
| Migration complexity | low-medium: one 6-8 h copy + ≤ 2 min writer pause; the pre-move compaction is a new job |
| When it is right | the disk budget is fixed at P20 and the team accepts Blob in the serving path and a restore-from-backup availability posture |

What A does not fix: a lifetime mint read still opens ~60 hot parts + ~450 cold day parts (compacted) → the old-mint floor stays ~500 k-4 M rows; Blob errors stay in the path; the copy/compaction job is one more thing to run.

## 26. Architecture Option B — Production Target

```
 Solana ──LaserStream gRPC (Processed + slots filter)──▶ st-indexerd (single writer)
   decode → validate → canonical trade | quarantine        Redis/WS fan-out at Processed (unchanged latency)
   ClickHouse live lane flushes rows of Confirmed slots (5 s / 20k), tokens, MV dedup, spill queue, preStop drain
        │ HTTP :8123 user st_writer
        ▼
 clickhouse-0 (E4ps_v6 · 32 GB · P30 1 TiB → PSSD v2 2 TiB)            single tier, storage policy `default`
   pulse.trades   RMT(ingest_version, is_deleted)  MONTH partitions  (mint, slot, sig_hash, event_index)  PK (mint, slot)  13 mo TTL  closed months → 1 part
      ├─ MV trades_recent_mv      ─▶ trades_recent (slot-ordered, 3 d)              ← slot-window readers
      ├─ MV candles_1s_mv         ─▶ candles_1s (day, 30 d) ─MV─▶ candles_1m (MONTH, 13 mo) ─5-min job─▶ candles_1h (RMT, 25 mo)
      ├─ MV mint_daily_mv         ─▶ mint_daily (month, no TTL; counters, fees, exec-fee, priced, high, uniq traders)
      └─ MV trader_pnl_daily_mv   ─▶ trader_pnl_daily (month, 13 mo, PROJECTION p_by_trader)
   pulse.transfers  same layout as trades (month, mint-first, 13 mo)
   holder_state RMT(ver, is_deleted) + zero-balance TTL  ·  state tables granularity 512/1024, ≤ 3 parts  ·  quarantine (mint-first)  ·  slot_ledger  ·  claim ledger
   pulse_repair.*  scratch copies for REPLACE PARTITION  ·  ops.ch_repair_log
   users: st_writer / st_interactive / st_background / ops_mcp_ro / st_ai_ro
 Blob trenchchcold:  ch-backups (nightly incremental + weekly full, soft-delete 14 d, versioning)  ·  ch-archive (Parquet months > 13 mo)
 milestone B (trigger = first successful restore drill): Replicated* tables, 3-pod Keeper, clickhouse-1 (E4ps_v6 + P30); interactive reads on the replica
```

| Aspect | Option B |
|---|---|
| Tables | §30: `trades` (single, month), `trades_recent`, `transfers`, `candles_1s/1m/1h`, `mint_daily`, `trader_pnl_daily`, `holder_state`, state, quarantine, `slot_ledger`, `txs_undecodable_claims`, `ops.ch_repair_log`; retired: `mint_price_summary`, `candles_1m_backfill_*`, `watermark`, the `hot_cold` policy |
| Engines | RMT(ingest_version, is_deleted) for facts and state; AMT for candles 1 s/1 m and rollups; RMT for the scheduled 1 h rung |
| ORDER BY / PARTITION | mint-first everywhere a mint is read; month partitions on facts and 1 m; day on 1 s; tuple() on state; `slot_ledger` by 2 M slots |
| Storage | local P30 now, 2 TiB by month 9-12; no object storage in the serving path; Blob = backups + Parquet archive |
| Ingestion | §33 |
| Queries | §36 lanes; every raw read bounded by mint; rollups lifetime |
| Candles | §31 |
| Replication | milestone B; async, `insert_quorum = 0`; reads on the replica with a lag check |
| Backfill / repair | §34 |
| Observability | §37 |
| Cost | ≈ $410/month now, ≈ $470 at 2 TiB, ≈ $740-800 with the replica (§39) |
| Failure modes | node loss = restore (hours) until milestone B, then minutes; disk full = alerts at 70/80 % with no eviction path to lose; Blob outage = backups late, serving unaffected; Keeper loss (B) = inserts fail until quorum returns, reads continue |
| Migration complexity | medium: Phase 3 is the same copy as A (one table instead of two), Phase 5 drains Blob instead of feeding it |
| When it is right | a single region, a single Solana-scale chain, ≤ ~3x today's ingest on 4 vCPU, retention ≤ 13 months raw online |

## 27. Architecture Option C — Scale

For ≥ 5x ingest, several chains, or multi-year online raw history.

```
 indexer(chain=solana) ─▶ shard S1 (writer + replica)  ┐
 indexer(chain=base)   ─▶ shard S2 (writer + replica)  ├─ Keeper (3, own pool) ─ Distributed tables over cluster `by_chain` (sharding_key = chain)
 indexer(chain=...)    ─▶ shard Sn                      ┘
   per shard: databases pulse_<chain> with the Option B DDL; local NVMe/PSSD v2 for ≤ 13 mo; trades_cold_<chain> on Blob with zero-copy replication for older months
   (the hot/cold two-table + Merge design of PROP is the right mechanism HERE: month partitions, one part per partition, written once by a nightly job)
   cross-chain screens: Merge/Distributed reads over pre-aggregated per-chain rollups only, never raw
   E8ps_v6+ per shard, 64 GB; PSSD v2 4-8 TiB tunable IOPS
```

| Aspect | Option C |
|---|---|
| Sharding | by chain, never by mint; one writer per chain; `Distributed` only for cross-chain rollup reads |
| Replication | 2 per shard (Replicated* engines), Keeper 3 on a dedicated pool |
| Storage | local tier ≤ 13 months per chain; Blob cold table (PROP §4.2 design) beyond that when the product needs > 13 months online |
| Cost | ≈ $2,400/month for 2 shards x 2 replicas (§39) |
| Failure modes | one shard = one chain; Keeper quorum = cluster-wide read-only inserts; cross-shard reads as slow as the slowest shard |
| Migration | from B: per chain, a database is moved to its own shard without touching the others |
| When | a second chain with Solana-scale volume, or Solana at ≥ 5x, or a product requirement for multi-year raw online |

**Trade-offs across A / B / C.** A is the cheapest and keeps Blob's latency, error rate and dust risk inside the interactive path; its old-mint read floor stays high. B costs ~$60-130/month more than A, removes an entire failure class and three moving parts, and gives the lowest read floor on a single node; its ceiling is ~3x today's volume and 13 months online. C is B per chain plus replication and a Blob cold tier; it is not cheaper or safer for a single Solana-scale chain and should not be built before the trigger.

---

## 28. Proposed Target Architecture

Option B, with the replica (milestone B) triggered by the first successful restore drill rather than by a product event, and Option C's per-chain database layout adopted from day one (`pulse` stays the Solana database; a second chain gets `pulse_<chain>` with the same DDL templates).

Decision register (each answers the seven questions of the brief):

| Decision | Production evidence | Problem solved | ClickHouse mechanism | Expected measurable improvement | New cost | New failure mode | Monitor |
|---|---|---|---|---|---|---|---|
| mint-first key, `signature` out | 98.8 % of trades bytes mint-filtered; bounded shapes still 8.7 M rows; ft-1 14-250x | 52 TB/day of single-mint scans, 2,917 kills/day | ORDER BY / PRIMARY KEY | rows per single-mint read 8.7-20 M → ≤ 0.12 M; kills → < 50/day; trades bytes −90 % | one 6-8 h copy, ≤ 2 min writer pause | slot-window readers 30-50x slower | `trades_recent` served/fallback counter; per-shape p95 |
| month partitions, single tier | EXPLAIN (7): cost = parts touched; 1,067 dust parts; Blob 3.1 % errors; cache admits nothing | old-mint floor, dust, Blob in the path | PARTITION BY month + `min_age_to_force_merge_on_partition_only` + TTL by part | lifetime mint read ≤ 15 granules; 0 Blob GETs; 45 GiB freed | P30 +$68, later +$125-200 | none new (removes one class) | parts per partition, disk %, TTL drops |
| Confirmed gate on the live lane | 210 fork pairs / 2 d folded twice; 3,763 phantom slots never closed; writer keeps the fork copy | phantoms in trades and every MV | `slots` filter in the gRPC request; writer buffer per slot | phantom rows → ~0; repair queue → formula changes only | candles/rollups lag by the confirmation delay (UNKNOWN, measure) | if slot status frames stop, the 30 s fail-open writes `unconfirmed` rows | `slot_status_lag_seconds`, `forked_rows_dropped_total`, `unconfirmed_rows_total` |
| tokens + MV dedup | 38 block-dedup hits in 35 d; restart double-folds | double folds, replay after restart | `insert_deduplication_token`, `deduplicate_blocks_in_dependent_materialized_views`, dedup window 10k | duplicate folds → 0; `ST_RESUME_FROM_SLOT` retired | writer keeps a durable chunk_seq | a token reused for different bytes silently drops a block (contract: token = f(bytes)) | `DuplicatedInsertedBlocks` per table, dedup outcome counter |
| rollups lifetime + extended | counter family 35 % of CPU; bounded probe 75,000x cheaper; folds match raw | raw scans for counters/fees/bounds/ATH | AMT states in `mint_daily` | families 1-8, 11 → 0 raw except < 1-flush-old mints | +6 columns, +1 MV rebuild | a wrong MV formula is wrong everywhere (versioned + parity check) | rollup-vs-raw disagree, formula_version |
| candle rungs 1 s / 1 m / 1 h (job) | 1 m chart 664 k rows / 100 parts; part arithmetic | chart cost; part churn | AMT + month partitions; RMT scheduled rollup | 1 m chart → ~1-2 k rows; parts −52 k/day vs PROP | a 5-min job | job failure = 1 h bars stale (fold from 1 m as fallback) | `candles_1h` built_at lag |
| partition-swap repair, versioned formulas | 700 k MutatePart visits/week; re-seed 121 GB from Azure/day | mutations, Blob re-reads | `REPLACE PARTITION FROM pulse_repair.*` | mutations → 0; p95 unaffected by repairs | scratch space = one partition | a swap replaces a partition atomically; a bad rebuild is a bad partition (verify step) | `ops.ch_repair_log`, mutation backlog |
| state tables at 512/1024, ≤ 3 parts | 1.02 M point reads/day at 8.5-157 k rows | 3.2 TB/day, 10 % CPU | index_granularity + forced merge | rows per point read → ~1.5 k | rebuild of 11 small tables (minutes each) | none | parts per table |
| lanes as users, log_comment | 100 % anonymous reads; one plaintext user | attribution, limits | users/profiles/constraints | timeouts attributable per shape; `=0` bypass closed | client changes | a misrouted job hits the interactive cap | per-lane quantiles |
| backups first, replica on first restore | RPO 65 d / infinite; pod immovable | data loss, upgrades | clickhouse-backup, Replicated*, Keeper | RPO 24 h → RTO minutes | $15 → +$331 | Keeper quorum | backup age, replica lag |

---

## 29. Complete Data Flow

```
SOURCE            Solana validators
                     │ Helius LaserStream gRPC, commitment Processed, filters: transactions(venues, tracked accounts) + blocks_meta + accounts(Pyth, program_data) + slots(all statuses)   ← the slots filter is new
INGESTION         st-indexerd (one pod, RollingUpdate with shadow-standby handover; today no preStop → preStop drain + readiness on cursor load)
                     │ decoder (venue programs, IDLs) → parser → validator
                     ├─ priced canonical trade ─────────────────────────────┐
                     ├─ unpriceable (dust, exotic quote) → trades_unpriced  │
                     ├─ undecodable → txs_undecodable / programs_undecoded  │
                     └─ every decoded event → Redis bus / WS (Processed, unchanged)
CANONICALISATION     writer: per-slot pending buffer → on SlotStatus Confirmed: release to the live lane; on Skipped: drop + count; > 30 s: release as lane='unconfirmed'
                     │ live lane: flush at 20k rows or 5 s; old-partition lane for rows > 3 d old; small-table inserters at 30 s; ledgers 60 s
                     │ every INSERT: insert_deduplication_token = epoch:lane:table:chunk_seq (chunk_seq durable in Redis before send), log_comment, ingest_version, sig_hash
                     │ on ClickHouse failure: 3 retries same token → spill file per lane (2 GiB) → replay in order; never drop
CLICKHOUSE           pulse.trades (month, mint-first)  ─MV─▶ trades_recent (slot-ordered 3 d)
                     │                                   ─MV─▶ candles_1s (day, 30 d) ─MV─▶ candles_1m (month, 13 mo) ─job 5 min─▶ candles_1h
                     │                                   ─MV─▶ mint_daily (month, lifetime)
                     │                                   ─MV─▶ trader_pnl_daily (month, 13 mo, p_by_trader)
                     │ pulse.transfers (month, mint-first) · holder_state · state tables · quarantine · slot_ledger · claims
                     │ TTL: trades/transfers 13 mo by part; before the drop, a monthly job exports the month to Blob ch-archive as Parquet
DERIVED / REPAIR     slot_ledger (every slot judged from the stream's Finalized status): missing → gap-heal (tokens) ; forked & already written → tombstone version
                     formula change → new MV body + formula_version → rebuild window into pulse_repair.* → REPLACE PARTITION → ops.ch_repair_log
                     parity checks (rollup vs raw sample, candle 1 m vs 1 s, holder state vs meta) → alert, never auto-mutate
API                  st-api (user st_interactive): tape / buyers / first-N from trades bounded by mint (+ slot); counters, fees, bounds, ATH from mint_daily + the in-RAM card;
                     wallet from trader_pnl_daily.p_by_trader; holders from holder_state FINAL per mint; charts from candles + LiveBarBook; KOL frontier from system.parts metadata
                     st-indexerd jobs (st_background): rebuilds, classifier (from mint_daily), trust/parity, 1 h candle job, archive export
FRONTEND             terminal chart (14 resolutions), tape, top traders, holders, wallet page, discover/search — WS for live edge, HTTP for history
```

---

## 30. Complete Table Design

Encoding: keep `String` for mint/trader/creator/pool/owner/signature in this cut and apply `CODEC(ZSTD(1))`; under a mint-first sort these columns compress 2.9x (`trader`) and 36x (`mint`) on ft-1 (runbook §5.5) and `signature` 1.36x. The `FixedString(32/64)` re-encoding PROP proposes saves a further ~27 % on `signature`/`trader` but requires every reader, writer, the ops MCP and dashboards to encode base58 at the boundary; it is deferred to a later rebuild and is not a condition of this design. `sig_hash = cityHash64(signature)` is computed by the writer (a `MATERIALIZED` column would also work but the writer must know it for the dedup key).

### 30.1 `pulse.trades` (canonical facts, single tier)

```sql
CREATE TABLE pulse.trades_v3
(
    block_time              DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    slot                    UInt64               CODEC(Delta, ZSTD(1)),
    mint                    String               CODEC(ZSTD(1)),
    sig_hash                UInt64               CODEC(ZSTD(1)),
    event_index             UInt16               CODEC(T64, ZSTD(1)),
    tx_index                UInt32 DEFAULT 4294967295 CODEC(T64, ZSTD(1)),
    signature               String               CODEC(ZSTD(1)),
    trader                  String               CODEC(ZSTD(1)),
    creator                 String               CODEC(ZSTD(1)),
    pool                    String DEFAULT ''    CODEC(ZSTD(1)),
    side                    Enum8('buy' = 1, 'sell' = 2),
    venue                   LowCardinality(String),
    ix_name                 LowCardinality(String),
    sol_amount_lamports     UInt64 CODEC(T64, ZSTD(1)),
    token_amount_raw        UInt64 CODEC(T64, ZSTD(1)),
    token_decimals          UInt8, token_decimals_known UInt8, token_decimals_authority UInt8,
    token_decimals_source   LowCardinality(String),
    fee_lamports            UInt64 CODEC(T64, ZSTD(1)),
    creator_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    buyback_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    network_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    counted_tip_lamports    UInt64 CODEC(T64, ZSTD(1)),
    router_fee_gross_lamports UInt64 CODEC(T64, ZSTD(1)),
    is_mayhem               UInt8,
    virtual_sol_reserves    UInt64 CODEC(T64, ZSTD(1)),
    virtual_token_reserves  UInt64 CODEC(T64, ZSTD(1)),
    real_sol_reserves       UInt64 CODEC(T64, ZSTD(1)),
    real_token_reserves     UInt64 CODEC(T64, ZSTD(1)),
    quote_mint              String DEFAULT ''    CODEC(ZSTD(1)),
    quote_amount_raw        UInt64 DEFAULT 0 CODEC(T64, ZSTD(1)),
    quote_decimals          UInt8 DEFAULT 0,
    quote_virtual_reserve_raw UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    quote_real_reserve_raw  UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    quote_usd               Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    sol_usd                 Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    quote_path              LowCardinality(String) DEFAULT '',
    quote_trust             LowCardinality(String) DEFAULT '',
    pre_price_sol           Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    post_price_sol          Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    ohlc_side_pool          UInt8 DEFAULT 0,
    ohlc_main               UInt8 DEFAULT 2,
    lane                    LowCardinality(String) DEFAULT 'live',
    writer_epoch            UInt64 DEFAULT 0,
    ingest_version          UInt64,                                   -- (writer_epoch << 32) | chunk_seq
    is_deleted              UInt8 DEFAULT 0,
    ingest_time             DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(Delta, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ingest_version, is_deleted)
PARTITION BY toYYYYMM(block_time)
ORDER BY (mint, slot, sig_hash, event_index)
PRIMARY KEY (mint, slot)
TTL toDateTime(block_time) + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 8192,
         non_replicated_deduplication_window = 10000,
         ttl_only_drop_parts = 1,
         min_age_to_force_merge_seconds = 604800,          -- 7 d: see the late-row note below
         min_age_to_force_merge_on_partition_only = 1,
         max_bytes_to_merge_at_max_space_in_pool = 64424509440,   -- 60 GiB: a closed month merges to one part
         max_suspicious_broken_parts = 1000;
```

Why each choice (evidence):

| Choice | Evidence | Alternative rejected |
|---|---|---|
| `ORDER BY (mint, slot, sig_hash, event_index)`, `PRIMARY KEY (mint, slot)` | 77 % of SELECT bytes are single-mint scans on trades (§6.4); Part 3 filter analysis: 94.8 % of trades calls and 98.8 % of trades bytes carry a mint predicate, and 70.1 % of those bytes are already slot/time-bounded; ft-1 A/B: 14-250x fewer rows per read, size −38.5 % (runbook §5.1, §5.5) | `(block_time, mint)`/`(slot, ...)`: the chain order serves only the slot-window readers (≈ 1,100 calls/day, served by `trades_recent`); `(venue, mint, ...)`: no reader filters venue without mint |
| `PARTITION BY toYYYYMM` (not day) | a single-mint read costs one granule per part touched; with day partitions an old mint pays ~one part per traded day (ft-1: 16-19 parts = ~110 k rows), with month partitions ≤ 13 closed parts + the open month; the ft-1 `transfers` specimen (§13) shows the day-partition floor on prod today | day partitions (PROP hot table): finer TTL granularity nobody needs once the table is single-tier; `tuple()`: one 250 GiB partition would make every merge and every TTL a whole-table operation |
| single tier on local SSD, no `hot_cold` policy | Blob today: 1.72 M GETs/day, 25 ms per GET, 3.1 % NetworkError responses (AUD §B.3; `infra.md` §5), 77 % of its egress inside killed queries, 45 GiB cache full; after the re-sort the cold set is read by history walks and cohort probes only (≈ 5 k reads/day); Blob storage costs $3.2/month (plus $22/month of read operations) vs a P20 → P30 step of $68/month (§39) | two tables + `Merge` view + nightly copy + staging + late-row lane (PROP §6): correct in the abstract, but it exists to keep ~130 GiB on a $3/month tier at the price of three more moving parts and the whole class of Blob failure modes |
| `ReplacingMergeTree(ingest_version, is_deleted)` | 171 two-mint keys/day and 0.16 % exact duplicates need "newest decode wins"; forked-out rows need a tombstone the reader can honour without a mutation | RMT(block_time): version ties; CollapsingMergeTree: sign rows are awkward for readers with `LIMIT 1 BY` |
| TTL 13 months, `ttl_only_drop_parts` | PROP's retention; product answer to "who needs > 13 months" is UNKNOWN; month partitions make the drop one part | never delete: at 1.9 GiB/day the disk doubles every ~10 months |
| `min_age_to_force_merge_on_partition_only`, 7 d | a closed month collapses to one part without an operator `OPTIMIZE`; the open month is never force-merged while it receives inserts. **Measured on ft-1 (T5):** the rule merges any partition whose parts are all older than the threshold, so one late row into a closed month re-qualifies the whole month (a ~55 GiB rewrite, ~10 min) once that row's part passes the age; 7 days bounds that to at most one rewrite per week per touched month, and the old-partition lane batches late rows by month (§33) | 24 h (a rewrite per late row per day); manual OPTIMIZE FINAL per month |
| codecs | AUD §C.4 column sizes: `signature` 1.02x, `trader` 1.35x, numerics 1.1-1.35x under the slot sort; T64/Delta on monotone-per-mint columns, Gorilla on prices | none |
| no skipping indexes | §17 | |

Reader view: `pulse.trades` stays the name every reader uses; the cutover is `EXCHANGE TABLES pulse.trades AND pulse.trades_v3` (proven on ft-1 25.3; **must be proven on 24.8 with the MVs attached in Phase 0**, or use `RENAME` with MV re-attach as the runbook's variant B).

### 30.2 `pulse.trades_recent` (slot-ordered, 3 days)

Exactly migration 0093: same columns, `ReplacingMergeTree(ingest_version, is_deleted)`, `PARTITION BY toYYYYMMDD(block_time)`, `ORDER BY (slot, sig_hash, event_index)`, `TTL block_time + 3 DAY DELETE`, `ttl_only_drop_parts = 1`, fed by `trades_recent_mv` from `pulse.trades` with `WHERE block_time >= now() - INTERVAL 3 DAY`. Readers: slot-window shapes only (F5 slot-landed, J3 consistency band, J7 recount band, gap-heal coverage probe, shed-redrive ranges, boot window, restart catch-up), routed by the existing `trades_recent.rs` decision. Cost: ~60 M rows / ~10 GiB, one part per flush. Evidence: ft-1 §5.3 (slot-window readers 30-50x slower on the mint-first key; 37x faster again when routed).

### 30.3 `pulse.transfers`

Same treatment as trades: `ReplacingMergeTree(ingest_version, is_deleted)`, `PARTITION BY toYYYYMM(block_time)`, `ORDER BY (mint, slot, sig_hash, event_index)`, `PRIMARY KEY (mint, slot)`, ZSTD on strings, TTL 13 months, single tier. Today's 1,936 Blob parts / 859 day partitions (one granule per part for a mint = 12 M rows read for one mint, AUD §F.1) become ≤ 14 parts. The transfers *writer* must be fixed first (rows/day 1.5-4.7 M vs 8-17 M in August; Part 4g) or the table stays partial whatever its layout.

### 30.4 Candles

```sql
CREATE TABLE pulse.candles_1s  -- as today + formula_version
( mint String CODEC(ZSTD(1)), ts DateTime CODEC(Delta, ZSTD(1)),
  open AggregateFunction(argMin, Float64, Tuple(UInt64, Int32)), high SimpleAggregateFunction(max, Float64),
  low SimpleAggregateFunction(min, Float64), close AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)),
  vol_sol SimpleAggregateFunction(sum, Float64), vol_token SimpleAggregateFunction(sum, Float64),
  trades SimpleAggregateFunction(sum, UInt64), buys SimpleAggregateFunction(sum, UInt64), sells SimpleAggregateFunction(sum, UInt64),
  formula_version SimpleAggregateFunction(max, UInt16) )
ENGINE = AggregatingMergeTree PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts)
TTL ts + INTERVAL 30 DAY DELETE
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000,
         min_age_to_force_merge_seconds = 21600, min_age_to_force_merge_on_partition_only = 1;

CREATE TABLE pulse.candles_1m AS pulse.candles_1s
ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(ts) ORDER BY (mint, ts)
TTL ts + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 4096, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000,
         min_age_to_force_merge_seconds = 86400, min_age_to_force_merge_on_partition_only = 1;
-- candles_1s_mv: today's 0127 body + `127 AS formula_version`, FROM pulse.trades WHERE is_deleted = 0
-- candles_1m_mv: today's 0015 body (chained from candles_1s) + max(formula_version)

CREATE TABLE pulse.candles_1h
( mint String CODEC(ZSTD(1)), ts DateTime CODEC(Delta, ZSTD(1)),
  open Float64, high Float64, low Float64, close Float64, vol_sol Float64, vol_token Float64,
  trades UInt64, buys UInt64, sells UInt64, formula_version UInt16, built_at DateTime )
ENGINE = ReplacingMergeTree(built_at) PARTITION BY toYYYYMM(ts) ORDER BY (mint, ts)
TTL ts + INTERVAL 25 MONTH DELETE SETTINGS index_granularity = 1024, ttl_only_drop_parts = 1;
-- written every 5 min by st-indexerd (st_background): the hours in [last_built - 2 h, now - 1 h) from candles_1m with -Merge
```

Read mapping: `1S` from 1 s; `5S/15S/30S` fold 1 s; `1` from 1 m; `3/5/15/30` fold 1 m; `60` from 1 h; `240/360/720/1440` fold 1 h; the open bucket from the indexer's `LiveBarBook` (unchanged).

### 30.5 Rollups

```sql
CREATE TABLE pulse.mint_daily
( mint String CODEC(ZSTD(1)), day Date,
  min_slot SimpleAggregateFunction(min, UInt64), max_slot SimpleAggregateFunction(max, UInt64),
  first_sig AggregateFunction(argMin, String, Tuple(UInt64, Int32)), first_time AggregateFunction(argMin, DateTime64(3,'UTC'), Tuple(UInt64, Int32)),
  last_sig AggregateFunction(argMax, String, Tuple(UInt64, Int32)), last_price AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)),
  trades SimpleAggregateFunction(sum, UInt64), buys SimpleAggregateFunction(sum, UInt64), sells SimpleAggregateFunction(sum, UInt64),
  priced_trades SimpleAggregateFunction(sum, UInt64), priced_buys SimpleAggregateFunction(sum, UInt64), priced_sells SimpleAggregateFunction(sum, UInt64),
  vol_lamports SimpleAggregateFunction(sum, UInt64), fees_lamports SimpleAggregateFunction(sum, UInt64),
  exec_fee_lamports SimpleAggregateFunction(sum, UInt128),
  high_price SimpleAggregateFunction(max, Float64),                     -- lifetime ATH = max over days
  uniq_traders AggregateFunction(uniqCombined64, String) )
ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(day) ORDER BY (mint, day)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 10000,
         min_age_to_force_merge_seconds = 3600, min_age_to_force_merge_on_partition_only = 1;
-- no TTL: ~90 k rows/day ≈ 5 GiB/year; it is the lifetime answer for counters, bounds, fees and ATH
-- mint_daily_mv: FROM pulse.trades WHERE is_deleted = 0, the same ordinal as candles (slot·2^30 + tx_index | hash30), no block_time cutover

CREATE TABLE pulse.trader_pnl_daily
( mint String CODEC(ZSTD(1)), trader String CODEC(ZSTD(1)), day Date,
  buy_lamports SimpleAggregateFunction(sum, UInt64), sell_lamports SimpleAggregateFunction(sum, UInt64),
  buy_tokens_raw SimpleAggregateFunction(sum, UInt64), sell_tokens_raw SimpleAggregateFunction(sum, UInt64),
  buys SimpleAggregateFunction(sum, UInt64), sells SimpleAggregateFunction(sum, UInt64),
  first_trade SimpleAggregateFunction(min, DateTime), last_trade SimpleAggregateFunction(max, DateTime),
  PROJECTION p_by_trader (SELECT * ORDER BY (trader, day, mint)) )
ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(day) ORDER BY (mint, trader, day)
TTL day + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 4096, non_replicated_deduplication_window = 10000;
```

`mint_price_summary` is retired: ATH = `max(high_price)`, first/last = `min(day)/max(day)` over `mint_daily` (≤ 400 rows per mint at granularity 1024 = one or two granules). This removes one MV target (17 k parts/day) and the "uncovered" fallback (family 11) at the same time.

### 30.6 Holder state

```sql
CREATE TABLE pulse.holder_state
( mint String CODEC(ZSTD(1)), owner String CODEC(ZSTD(1)), balance_raw UInt64 CODEC(T64, ZSTD(1)), slot UInt64 CODEC(Delta, ZSTD(1)),
  boot_epoch UInt32, ver UInt64, source LowCardinality(String), writer_epoch UInt64 DEFAULT 0, is_deleted UInt8 DEFAULT 0,
  ingest_time DateTime64(3,'UTC') MATERIALIZED now64(3) CODEC(Delta, ZSTD(1)) )
ENGINE = ReplacingMergeTree(ver, is_deleted) PARTITION BY tuple() ORDER BY (mint, owner)
TTL toDateTime(ingest_time) + INTERVAL 7 DAY DELETE WHERE balance_raw = 0
SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 10000;
-- weekly OPTIMIZE TABLE pulse.holder_state FINAL (8.7 GiB, ~5-10 min at 1 thread) instead of hash partitions
```

PROP's `PARTITION BY cityHash64(mint) % 32` is rejected: a holder_state flush covers thousands of mints (2,228 rows avg per insert, ~55 k mints/day), so every flush would produce up to 32 parts and the table would create ~500 k parts/day on its own (`max_partitions_per_insert_block` is 100, so it would not even throw). The read pattern (`WHERE mint IN (...)`, 2,842 calls/day) is a key lookup that partitions do not help.

### 30.7 State / lookup tables

`token_card`, `creates`, `coverage`, `holder_book_meta`, `graduations`, `cohorts`, `holder_snapshots`, `wallet_links`, `pools`, `dex_checked`, `exec_fee_inflated`, `creator_launch_history`: keep engine (`ReplacingMergeTree(version)`) and keys; rebuild with `PARTITION BY tuple()`, `index_granularity = 512` (1024 for `creates`, `cohorts`, `wallet_links` > 3 M rows), `min_age_to_force_merge_seconds = 300`, `min_age_to_force_merge_on_partition_only = 0`, `CODEC(ZSTD(3))` on `creates.uri/name/symbol`, `token_card.uri/description/image_url`, `cohorts.detail`. `creates` keeps `p_by_creator` and gains `p_by_slot`. Expected point-read cost: parts (≤ 3) x 512 = ~1.5 k rows/call vs 35-68 k today (§7 #13, #16, #18).

### 30.8 Quarantine, ledgers, ops

- `trades_unpriced`: `ORDER BY (mint, reason, slot, sig_hash, event_index)`, day partitions, 30 d (every reader filters mint first: family 10 unions it with trades per mint).
- `txs_undecodable`: append-only facts + `txs_undecodable_claims (venue, window_start, claimed_by, claimed_at, outcome) ReplacingMergeTree(claimed_at) ORDER BY (venue, window_start)`; claim = INSERT, read = `LIMIT 1 BY (venue, window_start)`. Zero mutations.
- `slot_ledger (slot, expected, landed, status Enum8(pending|ok|missing|forked|written_off), judged_at, ver) ReplacingMergeTree(ver) PARTITION BY intDiv(slot, 2000000) ORDER BY slot TTL judged_at + 30 DAY` (inserts are slot-sequential, so one partition at a time; ≈ 9 days per partition).
- `watermark` → Redis (the indexer already keeps the value in memory); `slot_expected` → month partitions.
- `ops.ch_repair_log (ts, table, unit, reason, rows_before, rows_after, duration_ms, actor, outcome) MergeTree PARTITION BY toYYYYMM(ts) ORDER BY (ts, table)`.
- system logs: `query_log` 14 d, `part_log` 14 d, `text_log` 7 d, `processors_profile_log` **off**, `trace_log` 3 d.

---

## 31. Candle Architecture

```
trades INSERT (rows of Confirmed slots only)
  └─ candles_1s_mv (0127 body + formula_version) ─▶ candles_1s (AMT, day, 30 d)
        └─ candles_1m_mv (0015 body + max(formula_version)) ─▶ candles_1m (AMT, MONTH, 13 mo)
              └─ every 5 min (st_background job): INSERT INTO candles_1h SELECT mint, toStartOfHour(ts), argMinMerge(open), max(high), min(low), argMaxMerge(close), sums, max(formula_version), now()
                 FROM candles_1m WHERE ts >= last_built - 2 h AND ts < toStartOfHour(now()) GROUP BY mint, hour   (RMT(built_at): a re-run replaces)
read (terminal/candles.rs, unchanged mapping): 1S from 1 s; 5S/15S/30S fold 1 s; 1 from 1 m; 3/5/15/30 fold 1 m; 60 from 1 h (current hour folded from 1 m); 240/360/720/1440 fold 1 h
open bucket: the FE builds the forming bar from `pulse_event` WS frames and resyncs with a /candles poll every 2 s (trenchers-datafeed.ts:4894-4930); the poll's ClickHouse tail read is served from the 64 MiB RAM ring for the settled prefix — keep, and move the settled prefix's authoritative source to candles_1s only when the ring is cold
gaps: not stored; `carry_unpriced_bars` on read (as today)
```

Rules:

1. A formula change ships as `ALTER TABLE candles_1s_mv MODIFY QUERY` **plus** a bump of `formula_version` in the MV body **plus** a rebuild of the window the product wants re-stated (`pulse_repair.candles_1s` from `trades` for each day, `REPLACE PARTITION`; then `pulse_repair.candles_1m` from the repaired 1 s for each month, `REPLACE PARTITION`; then the 1 h job re-runs for the range). Never a `DELETE`, never a read of cold raw data (with a single local tier there is none).
2. `candles_1s` day partitions are the repair unit for 1 s (one day ≈ 6-8 M rows); `candles_1m` month partitions are the repair unit for 1 m (≈ 27 M rows).
3. The trust ledger becomes a parity check (1 m vs 1 s per day, sampled; 1 h vs 1 m per hour) with an alert; it does not gate reads.
4. Expected costs: 1 s 17 k parts/day (unchanged), 1 m 17 k parts/day, 1 h 288 parts/day; 1 m chart 664 k → ~1-2 k rows/call; 1-day chart from 1 h ≤ 7,200 rows.

Why not the alternatives: §10.4.

---

## 32. Trade Architecture

```
canonical row = (mint, slot, sig_hash, event_index) + ingest_version + is_deleted + lane + every decoded field (§30.1)
states a reader can see:
  valid          present, is_deleted = 0                                   (readers: LIMIT 1 BY (mint, sig_hash, event_index) ORDER BY ingest_version DESC, or FINAL on a bounded range)
  unpriceable    trades_unpriced (reason)                                  (buyers union keeps reading it per mint)
  undecodable    txs_undecodable / programs_undecoded                      (claims via txs_undecodable_claims)
  forked         never written when the slot status says Skipped; if written under lane='unconfirmed' and later judged forked → tombstone version (is_deleted = 1)
  re-decoded     higher ingest_version, same key
  key collision  both legs written: the second leg of a tx on another mint is a different (mint, …) key — the drop at ingest (F-153) is a decoder bug, not a key constraint
physical: pulse.trades (month partitions, mint-first, 13 mo) + pulse.trades_recent (3 d, slot-first) fed by MV
readers:
  tape / buyers / first-N / current-day probes: pulse.trades WHERE mint = ? [AND slot BETWEEN]  (≤ a few granules)
  counters / fees / exec-fee / bounds / ATH / first-last: mint_daily (lifetime)
  slot windows (F5, J3, J7, gap-heal probe, shed ranges, boot window, catch-up ≤ 3 d): trades_recent
  wallet: trader_pnl_daily.p_by_trader
  repair / rebuild: pulse.trades by month partition (st_background)
```

Retention: 13 months online; before a month expires, `INSERT INTO FUNCTION azureBlobStorage('…/ch-archive/trades/YYYYMM.parquet', …) SELECT * FROM pulse.trades WHERE toYYYYMM(block_time) = M` (one background statement per month, verified by count), then the TTL drops the parts. The archive is readable with the same table function for audits; it is not in any product path.

Migration of the existing data (§40 Phase 3): month by month from today's `trades` into `trades_v3` on the P30 (`INSERT SELECT ... ORDER BY key`, `max_threads 2`, `max_insert_threads 1`), oldest first (Blob-resident months are read once, sequentially, off-peak), `OPTIMIZE PARTITION FINAL` per month, parity by `count()` and `uniqExact(mint, slot, sig_hash, event_index)`, then the hot days, then a ≤ 2 min writer pause for the delta and the `EXCHANGE`/`RENAME` + MV re-attach.

---

## 33. Ingestion Architecture

### 33.1 Contract

| Rule | Specification | Evidence for the rule |
|---|---|---|
| Commitment gate | Stream A adds a `slots` filter (`SubscribeRequestFilterSlots`, `filter_by_commitment = false`) so the indexer receives `SlotStatus` frames; rows are decoded and published to Redis/WS at **Processed** exactly as today, but the ClickHouse live lane flushes a slot's rows only once that slot is reported **Confirmed**. Rows of a slot later reported skipped/dead are dropped from the pending buffer and counted (`st_indexer_forked_rows_dropped_total{venue}`). If no Confirmed status arrives within 30 s the rows are flushed with `lane = 'unconfirmed'` and judged by the slot ledger later (fail-open, never lost) | today's phantom path: ~370 forked-slot rows/day reach `trades`, every MV and every bot (F-001/F-002); J7 judges 300 slots of one random hour per day and can only record (`recount.rs:148`, `sections/A-ingestion.md`); the stream never receives slot status (no `slots` filter, `laser.rs:1913-1966`). Processed→Confirmed lag: **UNKNOWN on this stream** (no metric); Solana's optimistic confirmation is typically 1-2 s. Measure it in Phase 0 before relying on it; the writer's 5 s batch age absorbs most of it |
| Batching | live lane: flush at `rows ≥ 20,000` or `age ≥ 5 s` (10 s is the fallback if part count must halve); state tables: `age ≥ 30 s`; ledgers/watermark: `age ≥ 60 s` or Redis; `slot_expected`: 30 s. Enforced by a boot assertion and the `ClickHouseFlushContract` alert | 5 s live cadence is proven (parts/h −62 % on 09-21); the 09-26→09-29 regression to ~1 s ran 3.3 days unalerted (§14); small tables at 5 s are 60 % of all parts created |
| Idempotency | every INSERT (trades, transfers, and every small-table inserter) sets `insert_deduplication_token = '<writer_epoch>:<lane>:<table>:<chunk_seq>'` where `chunk_seq` is durable (Redis) **before** the block is sealed and sent, so a retry or a post-restart replay re-sends the same rows with the same token; `deduplicate_blocks_in_dependent_materialized_views = 1` (already sent today) moves into the `st_writer` profile; every MV target gets `non_replicated_deduplication_window = 10000` (≈ 14 h at 5 s) | today's token is `tb2:<sha256 of the batch>:<n>` (`clickhouse.rs:7364-7437`): correct for an exact re-send, useless for a re-sealed batch after a restart (the restart replay re-inserts what the channel lost and double-folds, F-041) and absent on the ~20 small-table inserters; `DuplicatedInsertedBlocks` = 38 in 35 d. Mechanism verified in the 24.8 settings source; end-to-end proof of token dedup through a chained MV on the lab is a Phase 0 gate (ft-1 T2, §41) |
| Row identity | `(mint, slot, sig_hash, event_index)`; `ingest_version = (writer_epoch << 32) | chunk_seq`; a re-decode writes a higher version; a fork judged after the fact writes a tombstone (`is_deleted = 1`, higher version) | 171 two-mint keys/day; RMT(block_time) cannot order versions (§18) |
| Old rows | rows older than 3 days go through the old-partition lane with the same tokens into the same table (single tier, month partitions: a late row is a small part in a closed month; the 24 h force-merge folds it) | history walks wrote 374 dust day-partitions into Blob; month partitions + force merge bound the damage to ≤ 13 parts |
| Backpressure | producers block ≤ 2 s on a full channel, then the writer spills to a bounded local file per lane (2 GiB), replayed with the same tokens; a queue-fill gauge and `..._spilled_rows_total{lane}` replace the drop path | one bounded mpsc of 100,000 events, hard-coded (`clickhouse.rs:161`); 229 `try_send` sites crate-wide; a full channel drops the row from RAM (counted as `writer_send_failed` / `send_dropped`) and regresses the watermark so the gap healer re-fetches from chain (`bin/st-indexerd.rs:247`, `:2021-2033`); the indexer's own metrics show 5.70 M rows dropped and 438,684 saturation events in 7 d (`infra.md` §4); exhausted insert retries clear the rows from RAM (`:16796-16824`) |
| Deploy | `preStop`: stop consuming → flush all lanes → persist cursors (chunk_seq, confirmed slot) → exit; `terminationGracePeriodSeconds` ≥ the drain budget; readiness on the new pod after cursors load; `ST_RESUME_FROM_SLOT` retired once tokens make replay idempotent | today: RollingUpdate (maxSurge 1 / maxUnavailable 0) with a shadow-standby handover, **no preStop**, grace 60 s in the manifest while the code assumes 120 s (`st-indexerd.yaml:47`, `clickhouse.rs:1619`); the stop arm is first in the writer's biased select and never drains the channel (`:18152-18156`): whatever is queued at stop is abandoned uncounted |
| Timeouts | INSERT `send_timeout 30 s` / `receive_timeout 120 s`; 3 retries, same token; then spill | the live insert client has **no HTTP or socket timeout** (`clickhouse.rs:1598-1601`); retries 1 s / 4 s / 16 s; SOCKET_TIMEOUT 7,122 since restart |
| Client | one pooled `clickhouse` client per process; user `st_writer` for inserts, `st_interactive`/`st_background` for reads, `ops_mcp_ro` for the MCP; `log_comment = shape=<id> lane=<lane>` on every statement | no read carries a log_comment; one plaintext user for everything (§3) |

### 33.2 Expected effect (arithmetic, not a promise)

Parts per day = flushes/day x (1 + MV targets). At a 5 s live cadence (17,280 flushes) with targets {candles_1s → candles_1m, mint_daily, trader_pnl_daily, trades_recent}: 17,280 x 6 = **103.7 k parts/day** from trades; transfers 17.3 k; holder_state at 10 s 8.6 k; 20 state tables at 30 s 57.6 k; ledgers at 60 s ~10 k; `candles_1h` 288. Total ≈ **200 k/day vs ~470 k today**; at a 10 s live cadence ≈ 150 k. PROP's "< 60 k" is not reachable with PROP's own fan-out (5 candle rungs + 3 rollups + trades = 9 parts per flush = 155 k/day from trades alone at 5 s); §24 D4.

---

## 34. Backfill / Repair Architecture

```
detect
  slot_ledger (one row per slot, from the stream's SlotStatus Confirmed/Finalized frames; written by the writer, 30 s batches)
     status ok        expected (from BlockMeta tx count filtered by our programs) == landed
     status missing   landed < expected after 60 s        → gap-heal lane: bounded gRPC replay from_slot, same tokens (idempotent), old-partition routing if > 3 d
     status forked    slot reported Skipped/Dead after rows were written under lane='unconfirmed'  → tombstone versions for those rows + repair cells for the (mint, day) they touched
     status written_off  after N attempts (alert)
  parity (st_background, sampled hourly): rollup vs raw for 100 (mint, day) cells; candles 1 m vs 1 s for 20 mints; holder_state vs holder_book_meta for 20 mints → ops.ch_parity_log + alert; never auto-mutate
  formula/decoder change → operator-declared REPROCESS window
repair (all through pulse_repair.*, st_background, max_threads 1, priority 10, one unit at a time, never during the archive export)
  unit = (table, partition): trades month · candles_1s day · candles_1m month · mint_daily month · trader_pnl_daily month · candles_1h hour range (just re-run the job)
  1. INSERT INTO pulse_repair.<table> SELECT <the table's MV body> FROM pulse.trades WHERE <partition> AND is_deleted = 0
  2. verify: count() and the table's additive sums within tolerance; sampled key diff against the serving partition
  3. ALTER TABLE pulse.<table> REPLACE PARTITION <p> FROM pulse_repair.<table>     (atomic; old parts detach → dropped after 24 h)
  4. cascade finest → coarsest (1 s day → 1 m month → 1 h job)
  5. INSERT INTO ops.ch_repair_log
raw trades repair: a re-decode writes new versions through the normal writer (tokens); a wholesale re-decode of a month goes through pulse_repair.trades + REPLACE PARTITION (MVs do not fire on REPLACE: the derived partitions are rebuilt in the same run)
never: DELETE / ALTER UPDATE / DROP PARTITION + reinsert on a serving table; reads of the archive for repair
```

Why partition-level and not cell-level: AMT states cannot subtract; a cell-level repair needs a mutation; with phantoms excluded at ingest the only repair triggers are formula changes (day/month-sized by nature) and late history walks (additive, no repair needed). The existing gate/ledger machinery (`mint_daily_backfill_ledger`, fold-confirm, trust verifier, repair queue) is retired in Phase 4 and replaced by the parity job; the metric `st_indexer_rollup_answer_total{reason}` must show `gate_closed + zero_flag_off → 0`.

---

---

## 35. Storage Architecture

```
clickhouse-0 (E4ps_v6 → E8ps_v6 when CPU p95 > 2.5 cores)
  disk default: Premium SSD  P20 512 GiB (today) → P30 1 TiB at Phase 3 (the re-sort needs a copy: hot 145 GiB + scratch)
                → Premium SSD v2 2 TiB / 6,000 IOPS / 250 MB/s once a zonal node pool exists (or P40), before month 9
  all serving tables on `default`; storage policy `default` only; the `hot_cold` policy and the 45 GiB Blob cache are retired after Phase 5
  Azure Blob `trenchchcold`:
     ch-backups  : clickhouse-backup nightly incremental (14 d) + weekly full; soft delete 14 d, versioning on
     ch-archive  : Parquet exports of trades/transfers months older than 13 months (INSERT INTO FUNCTION azureBlobStorage(...) FORMAT Parquet), readable ad hoc via the table function
     ch-cold     : drained by Phase 5, then deleted
  weekly Azure disk snapshot of the data disk (4 kept)
```

| Decision | Evidence |
|---|---|
| One tier for serving data | after the re-sort and the rollup coverage, reads of data older than 60 days are the history walks and cohort probes (≈ 5 k/day); the 34-38 % of partition touches on Blob today are a symptom of the key, not a product need (AUD §D.4, Part 4 age buckets). Blob's measured cost is latency (25 ms per GET, AUD §E.6), errors (NetworkError 3.1 % of 30-day requests, 1.58 M responses), cache churn (11.8 GB/day evicted = written), dust (1,045 Compact parts of 1,365), and 77 % of its egress inside killed queries. Its measured benefit is $3.2/month of storage vs $68/month for the P20 → P30 step |
| Capacity: P30 now, PSSD v2 or P40 by month 9 | steady-state single-tier footprint at 13 months ≈ 13 x (55 GiB trades + 12 GiB transfers) + 60 GiB candles/rollups + 30 GiB state/holder + 30 GiB logs/scratch ≈ **1.0 TiB** at today's volume (Part 4a rows/month x 105 B/row); P30 covers the first ~9 months, then 2 TiB is needed (§38) |
| Blob for backups and archive only | no backups exist (RPO infinite); the sidecar is in the manifest since 07-27 and never deployed (`infra.md` §6); Parquet archive keeps the option of > 13-month history at $0.018/GB without any serving-path dependency |
| Disk throughput | today 140 MB/s avg / 243 p95 against a 150 MB/s cap, 65 % / 87 % busy (`infra.md` §2): the P20 is the saturated resource. The re-sort removes ~90 % of read bytes; P30 (200 MB/s, 5,000 IOPS) and PSSD v2 (tunable) give headroom for the copy phases and 2-3x growth |

If the disk budget is refused, the fallback is PROP's two-table hot/cold design on Blob with month partitions and one part per partition (§27, Option C mechanism) — not today's tiering.

---

## 36. Query Architecture

| Lane | User / profile | Callers | Limits | Cache policy |
|---|---|---|---|---|
| interactive | `st_interactive`: priority 1, `max_execution_time` 8 s (constraint 1..30), `max_memory_usage` 1.5 GB, `max_rows_to_read` 40 M, `max_bytes_to_read` 2 GiB, 24 concurrent, `cancel_http_readonly_queries_on_client_close = 1` | st-api routes (tape, wallet, charts, KOL, search), st-ws, st-botd, indexer reads that a user is waiting on | every query bounded by mint (+ slot/time from the mint's card) | normal |
| background | `st_background`: priority 10, `max_threads` 1, 300 s (1,800 for repair jobs), 400 MB (2 GB repair), 120 M rows, 4 concurrent | indexer jobs: rebuilds, probes, classifier, trust verifier, backfills, the 1 h candle job, hot→archive export | shape ids in `log_comment`; retries with backoff, never a descending-deadline ladder | `read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1` (irrelevant after Blob retirement) |
| writer | `st_writer`: `deduplicate_blocks_in_dependent_materialized_views = 1`, `max_insert_block_size` 1,048,576, 300 s | st-indexerd inserts only | | |
| ops / analytics | `ops_mcp_ro` (readonly 2, 30 s, 4 GB) and `st_ai_ro` | ops MCP, Grafana, st-ai | ad hoc | |
| default | nobody; `<min>1</min>` on `max_execution_time`, `max_memory_usage_for_user` 6 GB | | | |

Read placement after the redesign:

| Question | Served from | Raw `trades` read? |
|---|---|---|
| counters, fees, exec-fee, bounds (min/max slot), ATH, first/last trade | `mint_daily` (lifetime, no TTL) + the indexer's in-RAM card for the current minute | only for a mint with no `mint_daily` row yet (< 1 flush old) |
| tape page, first-N buyers, buyers-in-window | `trades` bounded by mint (+ slot range) | yes, ≤ a few granules |
| wallet page | `trader_pnl_daily.p_by_trader` | no |
| charts | candles 1s / 1m / 1h + LiveBarBook | no (the pool/quote-chart raw path must move to candles per pool or be bounded) |
| holders | `holder_state` (`FINAL` per mint) + `holder_book_meta` | no |
| slot-window consistency, catch-up, recount | `trades_recent` | no (unless window > 3 d) |
| classifier | `mint_daily` priced/uniq columns (day scan of 90 k rows) | no |
| repair / rebuild | `trades` month partition into `pulse_repair.*` | yes, one partition at a time, `st_background` |

Isolation: interactive and background are separated by user, priority and concurrency caps, not by node. When the replica exists (milestone B) interactive reads move to it and background stays on the writer.

---

## 37. Observability

Metrics and alerts PROP lists in §10 are kept; this review adds the ones the evidence says were missing:

| Signal | Why (evidence) | Implementation |
|---|---|---|
| `st_indexer_ch_flush_reason_total{table, reason}` + `ClickHouseFlushContract` | 3.3-day 1 s-cadence regression unnoticed | writer counter; alert when inserts/h per table > 1.5 x 3600/age |
| `ch_parts_created_per_hour{table}` and `ClickHouseNewPartsRateHigh` (> 2x 7-day baseline) | same | `ops.ch_parts_hourly` exported |
| `st_indexer_writer_channel_fill_ratio`, `..._spilled_rows_total`, `..._dropped_rows_total{producer}` | silent `try_send` drops (F-156) | writer gauges |
| `st_indexer_slot_status_lag_seconds{status}` (processed→confirmed) and `st_indexer_forked_rows_dropped_total` | the commitment gate's cost and benefit are unmeasured today | from the new `slots` filter |
| per-shape `log_comment` and `ch_query_duration_quantile{lane, shape, q}` | 100 % of reads are anonymous; families vanish when their text changes | every client sets `log_comment`; `ops.ch_query_shapes_hourly` keys on it |
| `ClickHouseInsertParseErrors` on `CANNOT_PARSE_INPUT_ASSERTION_FAILED` (257/day today, source not in `query_log`) | 9,073 since restart | `system.errors` exporter + `text_log` at Information for `HTTPHandler` |
| `ClickHouseQueryTimeouts` > 100/h, `ClickHouseReadonlyRejections` > 10/h | 14,174 kills and 8,506 Code-164 in 7 d, no alert fired | `ClickHouseErrorMetric_*` |
| `ClickHouseBackupStale` > 26 h, `ClickHouseDiskUsageHigh` 70/80 %, `ClickHouseDiskBusy` > 70 % for 30 m | no backups; disk 65-87 % busy | sidecar metric; node exporter |
| `ClickHouseMutationBacklog` > 0 and `ClickHouseDeletesPerDay` > 0 | mutations and deletes must become zero after Phase 4 | `system.mutations`, `query_log` |
| rollup-vs-raw disagreement, candle missing buckets, phantom rows judged/unrepaired, duplicate keys per day, repair units | correctness (§19) | trust verifier + `ops.ch_repair_log` |
| replica lag, Keeper quorum (milestone B) | | exporter |

Dashboards: extend `clickhouse-workload` with parts/partition heatmap per table, insert cadence per table (flush reason), merge write amplification, lane p50/p95/p99 by shape, disk util vs cap, repair log, data-quality panel.

---

## 38. Capacity Model

**Basis (measured).** Rows/month in `trades` by partition: Jun 2026 88 M, Jul 300 M, Aug 560 M, Sep ~536 M (`storage-and-data.md` §4.1); 15.1-21.0 M rows/day in September, 18.2 M on 09-29. Bytes per row: 173 B on the slot-first table today; **105 B on the mint-first table with ZSTD on `signature`/`trader`** (ft-1, 200.7 M rows, runbook §5.5); PROP's FixedString re-encoding would take it to ~80 B (estimate, not measured). Transfers 107 B/row (388 M rows / 38.75 GiB); at full ingestion 8-17 M rows/day (August), 4.5 M/day since 09-27. Candles 1 s ≈ 0.43 GiB/day (12.91 GiB / 30 d); candles 1 m ≈ 33 MB/day; `trader_pnl_daily` ≈ 115 MB/day (10.27 GiB / 90 d); `mint_daily` ≈ 14 MB/day; `holder_state` +240 M raw rows/month today (+~2 GiB/month net after zero-balance TTL and merges). Node: 4 vCPU at 1.43 avg / 2.28 p95 cores; disk 2,012 IOPS avg / 3,313 p95, 140.6 MB/s avg / 243.5 p95 (`infra.md` §2).

**Growth assumption.** Month-on-month volume was +240 % (Jun→Jul), +87 % (Jul→Aug), −4 % (Aug→Sep). The measured trend of the last two months is flat. The table below uses **flat** as the base case and shows **2x** (a new launchpad or chain) and **5x** as what-if columns, because no observed series supports a steady percentage.

### 38.1 Storage (target architecture, single tier, 13-month retention)

| Component | Now (after Phase 3) | +3 mo | +6 mo | +12 mo (flat) | +24 mo (flat; window full) | +12 mo at 2x | +12 mo at 5x |
|---|---|---|---|---|---|---|---|
| trades (105 B/row) | 185 GiB (1.76 B rows) | 240 | 295 | 400 GiB | ~720 GiB (13 x 57) | 760 | 1.8 TiB |
| trades_recent (3 d) | 10 GiB | 10 | 10 | 10 | 10 | 20 | 50 |
| transfers (107 B/row; assumes the writer is repaired to ~8 M rows/day) | 40 GiB | 115 | 190 | 330 GiB | ~340 GiB | 640 | 1.6 TiB |
| candles_1s (30 d) + candles_1m (13 mo) + candles_1h | 18 GiB | 21 | 25 | 32 | 35 | 65 | 160 |
| mint_daily (no TTL) + trader_pnl_daily x2 (projection, 13 mo) | 22 GiB | 45 | 70 | 115 | 120 | 230 | 570 |
| holder_state + holder book/meta/snapshots | 12 GiB | 16 | 20 | 28 | 40 | 55 | 140 |
| state, quarantine, ledgers, ops | 8 GiB | 9 | 10 | 12 | 14 | 20 | 40 |
| system logs (14 d query/part log, no processors_profile_log) | 10 GiB | 10 | 10 | 10 | 10 | 15 | 30 |
| merge/copy scratch (largest month partition x 1.2) | 70 GiB | 70 | 70 | 70 | 70 | 140 | 350 |
| **total** | **~375 GiB** | **~535** | **~700** | **~1.0 TiB** | **~1.35 TiB** | **~1.9 TiB** | **~4.7 TiB** |
| disk needed (≤ 75 % used) | P30 1 TiB | P30 | P30 | P30 → 2 TiB | 2 TiB (P40 or PSSD v2) | 4 TiB PSSD v2 | 8 TiB PSSD v2, second node |

Without the transfers repair the +12 mo total is ~0.7 TiB. If the product does not need 13 months of raw rows, a 6-month raw window halves the two big lines (the archive keeps the Parquet copy).

### 38.2 Compute, memory, I/O

| Resource | Now | Target after Phase 3-4 (flat) | 2x | 5x |
|---|---|---|---|---|
| reads/day | 51-67 TB finished + 16 TB killed (24 h); 32 TB pace on a quiet day | **< 6 TB**: point lookups 3.2 → ~0.3 TB; single-mint trades families 52 TB → ~1-2 TB (20-250x on ft-1); charts 0.4 TB; the rest unchanged ~2 TB | ~10 TB | ~25 TB |
| disk | 2,012 IOPS / 141 MB/s avg, 65 % busy on a 2,300 IOPS / 150 MB/s P20 | < 500 IOPS / < 30 MB/s avg (reads −90 %; writes 5 MB/s unchanged) | fits P30 (5,000 / 200) | needs PSSD v2 with 10-20 k IOPS or NVMe |
| CPU | 1.43 avg / 2.28 p95 of 4 (SELECT CPU 86.6 k core-s/day = 1.0 core; counter-rebuild pair = 35 % of it) | ~0.7 avg / 1.3 p95 (the counter/exec-fee/classifier families move to `mint_daily` reads; MV fold cost unchanged; merges −40 %) | ~1.5 / 2.5: still 4 vCPU | E8ps_v6 (8 vCPU / 64 GB) |
| RAM | 32 GB node, 24 Gi pod limit, `max_server_memory_usage` 20 GB; `MemoryTracking` p95 6.7 GB, max 18.99 GB (spikes from concurrent 4 GB queries); page cache 18.9 GB | 32 GB is enough; raise the pod limit to 28 Gi and the server cap to 24 GB (0.75 x RAM) so page cache is not charged against ClickHouse; mark cache 2 GiB → 1 GiB after part churn falls | 32 GB | 64 GB |
| network | pod rx 19 MB/s avg (Blob) | < 3 MB/s | | |
| replication (milestone B) | none | +1 node, +1 disk, 3 Keeper pods (~256 MiB each), replication traffic ≈ inserted bytes (18 GB/day) | | |
| object storage | 176 GiB Blob serving + 45 GiB cache on the P20 | backups ~200-400 GiB (14 daily incrementals + weekly full) + Parquet archive growing ~60 GiB/month after month 13 | | |

### 38.3 Parts and merges (§33.2)

| | Now (steady) | Now (regression window) | Target 5 s cadence | Target 10 s cadence |
|---|---|---|---|---|
| new parts/day (all pulse) | ~300 k | ~700 k | ~200 k | ~150 k |
| merge write bytes/day | ~150 GB | ~426 GB | ~90 GB | ~70 GB |
| active parts (server) | 7,225 | 8,787 max | < 3,000 (trades ≤ 40, transfers ≤ 40, candles_1m ≤ 30, state tables ≤ 3 each) | |
| mutations/day | ~6,700 + 100-750 deletes | | **0** | 0 |

---

## 39. Cost Model

List prices, region `germanywestcentral`, USD, from the Azure Retail Prices API on 2026-09-30 (`infra.md` §8); measured bill from Cost Management for the last 30 days (`infra.md` §7). The subscription is a Sponsorship (`Sponsored_2016-01-01`, billed in INR): no reservations or savings plans are purchasable, so all figures are pay-as-you-go.

| Line | Current (measured 30 d) | Option A (Blob kept, PROP hot/cold) | **Option B (single tier, target)** | Option C (2 shards x 2 replicas + Keeper) |
|---|---|---|---|---|
| ClickHouse VM | E4ps_v6 $177.0 | $160.6 | $160.6 (E8ps_v6 $321.9 only at ≥ 3x) | 4 x E8ps_v6 = $1,288 |
| data disk | P20 $81.4 | P20 $80.5 | **P30 $148.7** now; 2 TiB by month 9-12: PSSD v2 2 TiB + 5,000 IOPS + 200 MB/s ≈ $206, or P40 $284.9 | 4 x PSSD v2 2 TiB ≈ $824 |
| OS disks | $24.3 (incl. 9 orphaned surge-instance disks) | $21.7 | $21.7 | $87 |
| Blob storage | $3.2 (188.8 GB Hot) | ~$15 (800 GB cold at steady state) | **$4-8** (backups 200-400 GB) + Parquet archive $1/month per 60 GB | ~$30 |
| Blob operations | $22.0 (read ops; 1.72 M GETs/day) | ~$2 (GETs −95 %) | ~$0.5 (backup PUT/GET only) | ~$5 |
| egress | $52.9 internet (source pod UNKNOWN, not ClickHouse) + $11.3 intra-region | $60 | $55 (the intra-region line is Blob reads; it goes away) | $80 |
| snapshots | $7.6 | $10 (weekly disk snapshots, 4 kept: 0.05/GB x ~200 GB) | $15 (1 TiB disk, 4 weekly snapshots at Std HDD) | $60 |
| Keeper / replica | 0 | 0 | 0 (milestone B: +E4ps_v6 $160.6 + P30 $148.7 + P10 $21.7 = **+$331**) | included |
| **total / month** | **≈ $380** | **≈ $350** | **≈ $410 now → ≈ $470 at 2 TiB**; **≈ $740-800 with the replica** | **≈ $2,400** |

Where the money moves in Option B: −$22 Blob reads, −$11 intra-region egress, +$68 P30 (+$125 at 2 TiB). The disk is the only line that grows, and it grows with retention, which is a product decision (13 months raw; a 6-month raw window keeps the P30 for ~2 years). The replica is an availability purchase ($331/month), not a capacity one; §28 says when.

What is not in the table: engineering time. Option A carries a nightly copy job, a staging table, a three-member `Merge` view and a late-row lane; Option B carries none of those. Option A also keeps the Blob failure class (NetworkError 3.09 % of 51.4 M requests in 30 d; 2.35 % in the last 7 d, peak 2,848/h) inside the serving path, which no dollar line captures.

---

## 40. Migration Plan

Every phase: exact changes, expected impact, validation, rollback, risks. No phase requires trusting a number that the previous phase did not produce.

### Phase 0 — Measurement and safety (1 week, no user-visible change)

- **Changes:** (a) backups: create `ch-backups`, SOPS secrets, deploy the `clickhouse-backup` sidecar (StatefulSet orphan-recreate + one pod roll), Blob soft-delete 14 d + versioning on `trenchchcold`, one full backup, **restore it into the staging namespace and count rows** (the hard gate); take an `az snapshot` of the P20 first. (b) observability: `ClickHouseFlushContract`, `ClickHouseNewPartsRateHigh`, timeouts/readonly/parse-error alerts, backup-age alert, disk-busy alert; `log_comment = shape=<id> lane=<lane>` on every st-indexer and st-api statement (client change only). (c) engine proofs on the lab (ft-1 or `clickhouse-lab-0`, both 25.3, then **repeat on a 24.8.14.39 image** because prod is 24.8): token dedup through a chained MV; `EXCHANGE TABLES` with MVs attached; `REPLACE PARTITION` not firing MVs; `min_age_to_force_merge_on_partition_only` collapsing a closed month; month-vs-day read floor (ft-1 T1). (d) measure the Processed → Confirmed lag by adding the `slots` filter behind a flag that only logs. (e) before-benchmark: 24 h of `ops.v_ch_top_shapes_daily`, node disk, timeouts.
- **Expected impact:** none on prod traffic.
- **Validation:** `clickhouse_backup_last_backup_end` < 26 h; restore drill counts equal; lab proofs recorded in `benchmarks-ft1.md`.
- **Rollback:** n/a.
- **Risks:** the orphan-recreate of the StatefulSet restarts ClickHouse once (2-3 min); do it with the indexer's channel headroom in mind (it drops after ~25 s of trades at 100 k events; take the restart at the lowest-traffic hour and accept one gap-heal).

### Phase 1 — Low-risk fixes (1-2 weeks, flags and small tables, no big rebuild)

1. Users `st_writer`, `st_interactive`, `st_background` bound to the existing profiles; `<min>1</min>` on `max_execution_time` and `max_memory_usage_for_user 6e9` on `default`; st-api and st-indexer pointed at the lane users; `cancel_http_readonly_queries_on_client_close = 1` in every profile.
2. Code-164 caller: `transfers_backfill::traded_filter_sql` must not POST with `readonly = 1` (send the mint list as external data or a temporary table, or size the page under the GET limit). Find the `CANNOT_PARSE_INPUT` insert with `text_log` at Information for `HTTPHandler` (257/day).
3. Rollup coverage: extend `mint_daily_mv` with `exec_fee_lamports`, `priced_*`, `high_price`, `last_price`, `uniq_traders`; re-cut the fee tier to make `fee_model_current` true (MODIFY QUERY + rebuild of the affected days into `pulse_repair.mint_daily` + `REPLACE PARTITION`); switch counters, exec-fee, bounds (`min/max slot`), ATH and first/last to the rollup; retire `mint_price_summary` reads. Remove the descending-deadline ladder in `gap_heal` (one bounded read, one retry with backoff). Delete the two zero-result families (search cold fallback → `mint_daily`; J5 parity probe → `trades_recent` after Phase 3).
4. Small-table rebuilds (`CREATE TABLE ... AS` + `INSERT SELECT` + `EXCHANGE`, minutes each): `coverage`, `creates` (+ `p_by_slot`), `holder_book_meta`, `graduations`, `mint_daily` (granularity 1,024), `token_card`, `cohorts`, `holder_snapshots`, `wallet_links`, `pools` at granularity 512/1,024 with `min_age_to_force_merge_seconds = 300`. `creator_repair::window_mints_sql` (the 225 MB `DISTINCT` walk) paged on the key without `DISTINCT`.
5. Cadence: small-table inserters 30 s, `slot_expected` 30 s, `watermark` → Redis; the flush-contract assertion at boot.
6. Hygiene: `processors_profile_log` off; `query_log`/`part_log` 14 d; drop the 1,144 detached directories; stop the `candles_1m` Blob re-seed (flag off) — the formula history is re-stated in Phase 4 from local data.
- **Expected impact:** reads 51-67 → ~15-20 TB/day; kills 2,917 → < 500/day; point reads 35-157 k → < 3 k rows/call; parts/day −40 %; Code 164 → 0.
- **Validation:** `ops.v_ch_top_shapes_daily` before/after per family; `ClickHouseErrorMetric_READONLY` = 0; `rollup_answer_total{reason="gate_closed"}` trend.
- **Rollback:** every item is a flag or an `EXCHANGE` back.
- **Risks:** low; the MV rebuild of the fee tier needs a backup < 24 h old (Phase 0).

### Phase 2 — Ingestion contract (1-2 weeks, writer code)

- **Changes:** sequence-based durable tokens on every inserter (trades, transfers, small tables); `deduplicate_blocks_in_dependent_materialized_views` in the `st_writer` profile; `non_replicated_deduplication_window = 10000` on every MV target; INSERT timeouts; spill-to-disk queue with fill/spill/drop metrics; preStop drain + grace 180 s + readiness on cursor load; the `slots` filter and the Confirmed gate behind `CH_CONFIRMED_GATE` (default off until the Phase 0 lag measurement says the delay is acceptable; then on); `slot_ledger` written from slot status; `trades_recent` (0093) provisioned and seeded (three boots as documented) so the slot-window readers are ready before Phase 3.
- **Expected impact:** duplicate folds → 0 (parity job shows `disagree = 0` on a 24 h cohort); rows lost per deploy → 0; phantom rows in `trades` → ~0; `gate_closed + zero_flag_off` → 0 and the gate retired.
- **Validation:** `DuplicatedInsertedBlocks` per target after a forced replay; restart drill with a known slot range; `forked_rows_dropped_total` vs J7's phantom count over a week (J7 stays on as the independent check).
- **Rollback:** `CH_*` kill switches per feature.
- **Risks:** medium (writer code); the Confirmed gate adds latency to candles/rollups equal to the confirmation delay (UNKNOWN until Phase 0 measures it).

### Phase 3 — Trades storage (P30 first; 1 day of work, 6-8 h of copy, ≤ 2 min writer pause)

- **Changes:** (a) expand the data disk P20 → P30 online (as done for P10 → P20 on 08-26); (b) `pulse.trades_v3` (§30.1) empty; (c) copy oldest months first from Blob-resident partitions (each month read once, sequentially, `st_background`, off-peak: ~550 M rows ≈ 1-1.5 h per month at the ft-1 rate scaled to 4 vCPU), `OPTIMIZE PARTITION FINAL` per month, parity per month; (d) copy hot days; (e) pause the writer (scale to 0 or the standby handover), copy the delta by slot range, `EXCHANGE TABLES pulse.trades AND pulse.trades_v3` (proven in Phase 0 on 24.8 with MVs attached; otherwise `RENAME` + re-attach the 4 MVs from prepared statements), set `CH_TRADES_MINT_ORDERED = 1`, resume; (f) keep `trades_old` 7 days (raise `max_table_size_to_drop`), then drop; the Blob partitions go with it.
- **Expected impact:** single-mint rows/call 8.7-20 M → ≤ 0.12 M; kills → < 50/day; trades read bytes −90 %; disk busy < 25 %; 0 Blob GETs from trades; trades on disk 283 → ~185 GiB.
- **Validation:** the §41 family table, first hour and first 24 h; slot-window shapes on `trades_recent` (served/fallback counters).
- **Rollback:** `EXCHANGE` back / `RENAME` back, re-attach MVs, flag off; < 5 min; the delta written to `trades_v3` in between is copied back by slot range.
- **Risks:** medium; mitigations: backup < 24 h, rehearsal on ft-1 (0092 runbook), the read-path flag; disk: P30 gives 1 TiB for a 185 GiB copy + 145 GiB hot + 138 GiB Blob read-through cache (the copy reads Blob through the cache; set `read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1` on the copy so it does not evict the interactive set).

### Phase 4 — Derived tables (2-3 weeks, all built beside the old objects, switched by read flag)

- **Changes:** `candles_1m_v2` (month) seeded from the old `candles_1m` (one pass, local), MV re-pointed; `formula_version` columns; `candles_1h` + job; `mint_daily` no TTL + new states (done in Phase 1) and the `mint_price_summary` MV dropped; `trader_pnl_daily` TTL 13 mo + `p_by_trader` (`ALTER ADD PROJECTION` + `MATERIALIZE`, ~10 GiB) then `idx_trader` and `idx_mint` dropped from trades; `txs_undecodable_claims` ledger; partition-swap repair job + `ops.ch_repair_log`; candle history re-stated under formula 127 for the window the product wants (from local `trades` only); retire the trust/backfill/fold-confirm/gate machinery in favour of the parity job; `holder_state` → RMT(ver, is_deleted) + TTL + weekly OPTIMIZE (rebuild beside, EXCHANGE).
- **Expected impact:** mutations 0; lightweight DELETE 0; 1 m chart 664 k → ~1-2 k rows/call; wallet page 9 M → < 50 k rows/call; parts/day ≈ 200 k; no Blob reads from candles.
- **Validation:** candle parity 1 m vs 1 s (1,000 random cells); `MutatePart` rate 0; `ops.v_ch_top_shapes_daily`.
- **Rollback:** read flags per rung; the old tables stay until Phase 7.
- **Risks:** medium; each object is additive.

### Phase 5 — Transfers, single tier, Blob retirement (1-2 weeks)

- **Changes:** transfers writer repaired (the 30 %-of-August rate is a source problem, not storage) then `transfers_v3` (§30.3) by the Phase 3 procedure; the `hot_cold` policy removed from every table; the 45 GiB cache freed; the monthly Parquet archive job + TTLs (13 mo) enabled; `ch-cold` drained and deleted after the archive of anything the product wants; weekly disk snapshots.
- **Expected impact:** transfers per-mint reads 12 M → ~10 k rows; Blob GETs 0 from serving; disk growth = net data growth only.
- **Validation:** `AzureGetObject` rate = backup traffic only; `system.parts` per disk = `default` only.
- **Rollback:** the policy can be re-attached; the archive is additive.
- **Risks:** low.

### Phase 6 — Replica + Keeper (trigger: Phase 0's restore drill passed and Phase 3 done)

- **Changes:** 3-pod Keeper (own PDB, three nodes), tables converted to `Replicated*` via the `convert_to_replicated` flag file per table (24.8), `clickhouse-1` on a second E4ps_v6 + P30, st-api reads via a service with `load_balancing = first_or_random` and a lag check; PDB on ClickHouse relaxed so nodes can drain.
- **Expected impact:** reads survive a writer restart; upgrades (24.8 → 25.x LTS) become rolling; RTO minutes.
- **Validation:** `ReplicasMaxAbsoluteDelay` < 10 s; a drain of the writer node with reads unaffected.
- **Rollback:** the non-replicated tables stay until the replica is verified.
- **Risks:** medium (one restart per converted table).

### Phase 7 — Decommission

`trades_old`, `transfers_old`, `candles_1m` (old), `candles_1m_backfill_*`, `mint_price_summary` + MV, `trade_rollup_5m` (never used), `idx_mint`/`idx_trader`, `watermark`, the 9 empty tables, `wt` leftovers if unused, the `hot_cold` policy and `blob_cached` disk from `storage.xml`, `clickhouse-static-pv.yaml`, obsolete migrations recorded as retired; the ops collector's 14 DDL/hour replaced by `CREATE ... IF NOT EXISTS` once at boot.

---

## 41. Validation / Benchmark Plan

Measure with the ft-1 harness (`k8s/testing/benchmark`, workload built from prod `query_log`) for families, and with `ops.*` + Prometheus for system metrics, 24 h before and after each phase. Every row below has a measured "before" from this review.

| Family / metric | Before (2026-09-30) | After Phase 1 | After Phase 3 | After Phase 4/5 |
|---|---|---|---|---|
| counter rebuild per mint (h1980…, h9599…) | 22 k calls, 26 TB, 8.7-20 M rows/call, p95 15 s, 2,600 kills | < 2 k calls (< 1-flush-old mints), p95 < 1 s | rows/call < 150 k, p95 < 0.5 s | same |
| exec-fee (h4173…, h11405…) | 27 k calls, 9.7 TB | 0 raw (rollup) | | |
| min/max slot, min(slot) (h6421…, h2047…) | 7.3 k calls/day (139 k/week), 6.4 TB | 0 raw (rollup) | | |
| ATH raw (h15715…) | 2 k calls, 1.1 TB, 48 kills | < 100 calls | | 0 (from mint_daily) |
| tape (h9667…) | 441 calls, 35 M rows/call, p95 3.8 s | | < 100 k rows/call, p95 < 100 ms | |
| top traders per mint (h12387…) | 1.3 k calls, 4.6 M rows/call | | < 200 k rows/call | |
| wallet (h2664…) | 148 calls, 9 M rows/call, unlaned | | | < 50 k rows/call (projection) |
| classifier (h6915…, h4017…) | 731 calls, 5.2 TB, p95 17-39 s | from mint_daily: < 0.1 TB, p95 < 5 s | | |
| creates FINAL page (h1791…) | 7.2 k calls, 4.2 M rows/call | < 20 k rows/call (projection + LIMIT 1 BY) | | |
| point lookups (coverage, creates, holder_book_meta, graduations, mint_daily) | 1.02 M calls, 8.5-157 k rows/call, 3.2 TB | < 3 k rows/call, < 0.3 TB | | |
| 1 s chart / 1 m chart | 20 k / 664 k rows per call; p95 27 / 97-842 ms | | | < 2 k rows/call both; p95 < 30 ms |
| Code 164 / Code 27 per day | 5,051 (14 h) / 257 | 0 / 0 | | |
| whole SELECT bytes/day | 51-67 TB finished + 16 TB killed | < 20 TB | < 6 TB | < 5 TB |
| rows read / rows returned | 4,547x | < 800x | < 100x | < 50x |
| SELECT p50 / p95 / p99 | 7 / 129 / 948 ms | 5 / 80 / 500 | 4 / 40 / 300 | 4 / 30 / 200 |
| Code 159 per day | ~2,100 (7 d avg) | < 500 | < 50 | < 10 |
| Azure GETs / bytes per day | 1.72 M / 2.14 TB | 0.5 M | < 50 k (copy traffic) | backups only |
| new parts / day (all pulse) | ~300 k steady, 700 k regressed | < 200 k | | ≈ 200 k at 5 s, < 150 k at 10 s |
| merge write bytes / day | ~150-250 GB | | | < 90 GB |
| MutatePart events / day | 30-180 k | | | 0 |
| active parts | 7,225 | < 5,000 | < 3,500 | < 3,000 |
| trades on disk | 283 GiB | 283 | ~185 GiB | ~185 (+ transfers ~40) |
| disk busy avg / p95 | 65 % / 87 % | < 45 % | < 25 % | < 20 % |
| insert p95 (trades) | 106 ms | ≤ 110 | ≤ 110 | ≤ 110 |
| duplicate folds (parity disagree on a 24 h cohort) | 0.0004 % fork pairs + restart double-folds | | 0 (Phase 2) | 0 |
| rows dropped by the writer / 7 d | 5.70 M | | 0 (Phase 2) | 0 |
| phantom rows visible | 79-131/day, never removed | | ~0 (Phase 2) | 0 |
| rollup answers refused (`gate_closed + zero_flag_off`) | 42 % | < 5 % | | 0 |
| backups | none | nightly + restore drill (Phase 0) | | |

Engine proofs already obtained on ft-1 (ClickHouse 25.3.8; `benchmarks-ft1.md`; each to be repeated on a 24.8.14.39 image in Phase 0): token dedup through a two-level MV chain works and a repeated 3 M-row / 3-block insert is dropped entirely (T2 i, v); block-hash dedup on the source alone does **not** protect the MV targets (T2 iv), which is why the token is mandatory; `deduplicate_blocks_in_dependent_materialized_views = 0` double-counts the targets (T2 ii); `REPLACE PARTITION` does not fire MVs (T5); `EXCHANGE TABLES` keeps the MV attached to the *name*, so a build-then-swap of the MV source is safe (T6); `Merge` + `FINAL` and read-in-order behave as described in §24 D1 (T3); hash partitioning fans one block into 32 parts (T4); month vs day read floors as in §13.4 (T1).

Commands that produce these numbers (all read-only):

```sql
-- family cost before/after (run on prod through the ops MCP or as ops_mcp_ro)
SELECT normalized_query_hash, count(), sum(read_rows)/count() AS rows_per_call, sum(read_bytes), quantile(0.95)(query_duration_ms), countIf(type != 'QueryFinish')
FROM system.query_log WHERE event_date >= today() - 1 AND query_kind = 'Select' AND type IN ('QueryFinish','ExceptionWhileProcessing')
GROUP BY normalized_query_hash ORDER BY sum(read_bytes) DESC LIMIT 30;
-- parts and merges per day
SELECT toDate(event_time) d, countIf(event_type='NewPart'), countIf(event_type='MergeParts'), sumIf(size_in_bytes, event_type='MergeParts'), countIf(event_type='MutatePart')
FROM system.part_log WHERE database='pulse' AND event_time >= now() - INTERVAL 7 DAY GROUP BY d ORDER BY d;
-- single-mint read floor on the new table (repeat for 20 mints of mixed age)
EXPLAIN indexes = 1 SELECT count() FROM pulse.trades WHERE mint = 'M';
-- parity: rollup vs raw for a closed day
WITH raw AS (SELECT mint, count() t, sum(sol_amount_lamports) v FROM pulse.trades WHERE toYYYYMM(block_time)=202609 AND toDate(block_time)='2026-09-28' AND mint IN (...) GROUP BY mint)
SELECT mint, t, sum(trades), v, sum(vol_lamports) FROM raw JOIN pulse.mint_daily USING mint WHERE day='2026-09-28' GROUP BY mint, t, v;
-- dedup proof (lab): insert the same block twice with the same token, then
SELECT sum(trades) FROM pulse.mint_daily WHERE mint = 'M' AND day = today();
-- Blob traffic must go to zero from serving
SELECT sum(ProfileEvents['AzureGetObject']) FROM system.query_log WHERE event_date = today() AND user IN ('st_interactive','st_background');
```
Prometheus: `rate(node_disk_io_time_seconds_total{device="sdb"}[10m])`, `clickhouse:parts_created:rate15m`, `clickhouse:timeouts:increase6h`, `ClickHouseErrorMetric_READONLY`, `st_indexer_ch_rows_total{outcome="send_dropped"}`, `clickhouse_backup_last_backup_end`.

---

## 42. Risks

| Risk | Likelihood / impact | Mitigation |
|---|---|---|
| The restore drill fails (backup mechanics never exercised on prod's 24.8 + Blob) | medium / blocks everything | run it first; the ft-1 local drill proved the mechanics on 25.3; a P20 snapshot is the fallback |
| `EXCHANGE TABLES` on 24.8 detaches MVs or misbehaves with the `Merge`-less design | low-medium / a failed cutover | Phase 0 proof on a 24.8 image; `RENAME` + re-attach variant B ready |
| Confirmed-gate latency is larger than expected (LaserStream delivers status late or not at all) | unknown / candles and rollups lag | Phase 0 measurement behind a log-only flag; 30 s fail-open; gate off = today's behaviour |
| Token dedup through chained MVs does not behave as documented on 24.8 for non-replicated tables | low / double folds persist | lab proof (T2); the parity job catches it |
| Month partitions make the open month's merges large (a 25 + 25 GiB merge ≈ 17 min at 100 MB/s) and scratch space tight | medium / merge backlog | `max_bytes_to_merge_at_max_space_in_pool` 60 GiB, P30 headroom, `ClickHouseMergeBacklog` alert; day partitions remain the fallback (0092 DDL) |
| Late rows (history walks, heals) into closed months trigger whole-month force-merges (ft-1 T5: any partition whose parts are all older than the threshold re-merges) | medium / ~10 min rewrites | 7-day threshold, old-partition lane batches by month, alert on merges > 30 GiB/day for closed partitions; worst case a few small parts per month (a few granules per mint read) if the threshold is raised |
| The transfers writer is not repaired and the table stays partial | high / product data gap unrelated to storage | tracked as a source defect (§19 #13); storage change proceeds regardless |
| Product needs > 13 months of raw rows online | unknown / disk cost | Parquet archive keeps the data; retention is a knob, not a rebuild |
| Retention/disk budget refused | medium / Option A instead | Option A keeps everything except the single tier; the rest of the plan is unchanged |
| The indexer's 100 k channel and drop path stay until Phase 2 while Phase 1 changes read cadence | low | Phase 1 does not touch the writer |
| Node cordon/surge behaviour (8 cordons in 10 days, `provisioningState: Failed`) hits during a copy | medium / a copy restarts | copies are per partition and idempotent (tokens on the copy INSERTs; verify-then-drop) |
| The 45 GiB cache freed on P20 is consumed before P30 arrives | low | P30 before Phase 3 |
| 24.8 → 25.x upgrade needed for refreshable MVs or lightweight-update improvements | n/a | not on the critical path; the design uses only 24.8 features |

---

## 43. Open Questions

Marked UNKNOWN in the evidence and not resolvable from this session:

1. **Processed → Confirmed delivery lag on this LaserStream tee** (no slot frames are subscribed today). Decides how much latency the Confirmed gate adds to candles/rollups. Measure in Phase 0.
2. **Source of the 9,073 `CANNOT_PARSE_INPUT_ASSERTION_FAILED` and ~180/day failed inserts** (they never reach `query_log`). `text_log` at Information for `HTTPHandler`, or the indexer's insert error log by table.
3. **The `wt` database** (`wt.token_identity`, `wt.fills`): sizes, DDL, part health — invisible to `ops_mcp_ro`; grant read access to the ops user.
4. **Which pod produces the $52.9/month internet egress on the ClickHouse node** (ClickHouse's own tx is 116 GB/7 d). VNet flow logs.
5. **Whether the August cold partitions still hold the 22.9-39.4 % duplicate rows** `mint_daily_confirmed` recorded on 09-19 (91.5 M surplus rows). A bounded `uniqExact` per August day on the Blob tier (slow) or the Phase 3 copy's parity step will answer it.
6. **Product retention requirement for raw trades and transfers** (13 months is PROP's number; nothing has ever been deleted).
7. **Peak trades per second** (the writer batches; `slot_expected` per slot would give a per-0.4 s peak; not aggregated here).
8. **Why the live pool sizes are 2x `system.server_settings`** (merges pool 64 vs 32): a `config.d` override not reflected in the table.
9. **Who cordoned the chpoole4 node 8 times in 09-06..09-16 and created 9 surge instances** (activity log older than 14 d).
10. ~~Whether the ft-1 PVC still holds the mint-first 0092 table~~ — it does (316.6 M rows, 19 data-bearing days under its 30-day TTL); the experiments in `benchmarks-ft1.md` ran on it and the StatefulSet was scaled back to 0. Open: the same proofs on a 24.8.14.39 image, and a like-for-like disk (ft-1 is D4ps_v6 + Standard SSD).
11. **Client-side ClickHouse latency and timeouts as seen by st-api** (no metrics exist; only ClickHouse's own `query_log`).

---

## 44. Final Architectural Decisions

1. **Key:** `pulse.trades` and `pulse.transfers` are re-sorted `(mint, slot, sig_hash, event_index)`, `PRIMARY KEY (mint, slot)`, `ReplacingMergeTree(ingest_version, is_deleted)`, ZSTD on every string, T64/Delta/Gorilla on numerics; `signature` stays a column. (PROP: agreed.)
2. **Partitions and tier:** month partitions, one local tier (P30 now, 2 TiB by month 9-12), 13-month TTL by part, closed months forced to one part, Parquet archive on Blob, Blob for backups. No hot/cold table pair, no `Merge` view, no nightly copy, no serving-path object storage. (PROP: rejected on this point.)
3. **Slot-window readers:** `trades_recent` (0093) slot-ordered, 3 days, fed by MV; catch-up chunked. (PROP: conditional; here unconditional.)
4. **Ingestion:** rows enter ClickHouse only for Confirmed slots (stream `slots` filter, per-slot buffer, 30 s fail-open); sequence-based durable tokens on every inserter; MV dedup in the writer profile; spill queue; preStop drain; 5 s / 20 k cadence for trades, 30 s for state tables, 60 s or Redis for ledgers; INSERT timeouts; one pooled client per process; `st_writer` user. (PROP: agreed except the fork handling, which moves from judge-and-repair to gate-at-ingest.)
5. **Candles:** 1 s (MV, day, 30 d) and 1 m (MV chained from 1 s, month, 13 mo) as today plus `formula_version`; `candles_1h` as a 5-minute scheduled `ReplacingMergeTree` rollup; every other resolution folded at read; open bucket in memory. No 5 m/15 m MV rungs. (PROP: rejected on the chain depth.)
6. **Rollups:** `mint_daily` lifetime (no TTL) with fee/exec-fee/priced/high/uniq states and the same ordinal as candles; `trader_pnl_daily` 13 months with `p_by_trader`; `mint_price_summary` retired; the gate/ledger machinery replaced by a parity job. (PROP: partly agreed; extensions agreed, retirement of the gate and of the summary are new.)
7. **State tables:** granularity 512/1,024, ≤ 3 parts, ZSTD(3) on text, `creates.p_by_slot`; indexer point lookups served from its cache. (PROP: agreed.)
8. **holder_state:** `RMT(ver, is_deleted)`, no partitioning, zero-balance TTL, weekly `OPTIMIZE FINAL`. (PROP: hash partitioning rejected.)
9. **No mutations:** claim ledger for `txs_undecodable`; partition-swap repair for every derived table; `ops.ch_repair_log`. (PROP: agreed.)
10. **Lanes:** three users bound to the existing profiles, `log_comment` shape ids everywhere, cancel-on-close, `<min>` constraints. (PROP: agreed.)
11. **Backups first; replica on the first successful restore** (Keeper 3, `clickhouse-1` E4ps_v6 + P30, async replication, interactive reads on the replica). (PROP: agreed on mechanism, trigger made concrete.)
12. **Multi-chain:** one database per chain on the same cluster with the same DDL templates; sharding by chain only when a chain needs its own node. (PROP: agreed on "shard by chain", database-per-chain is the intermediate step.)
13. **Targets stated by arithmetic:** ≈ 200 k parts/day at 5 s, < 6 TB/day reads, 0 mutations, 0 Blob GETs from serving, p95 < 40 ms, kills < 50/day, disk busy < 25 %, RPO 24 h.

---

# Final Answer

**1. What is wrong with our current ClickHouse implementation?** The most-read table is sorted by the chain's order, so the 94.8 % of trade reads that ask for one mint pay a bloom-filter floor of 5-45 M rows and 12.5 % of the counter rebuilds die at their deadline; the same layout is why 51.9 TB of the 67 TB read every day are single-mint scans and why 75 % of Blob egress is inside killed queries. Around it: half the table is an uncompressed base58 signature; the cold tier is 3,300 frozen parts (1,067 under 10 MiB) that `prefer_not_to_merge` will never fix; 1.02 M point lookups a day read 8-157 k rows each for one row; a 7 MiB table takes 6,700 mutations a day as a lock; candles are repaired by lightweight deletes and re-seeded from Blob; every flush writes six parts and a 3-day 4x cadence regression went unnoticed; forked-slot copies are written, kept, and folded into every rollup while the confirmed copy lands later; the writer drops rows when its 100 k channel is full (5.7 M in 7 d) and abandons the channel on stop; 42 % of rollup answers are refused by a gate built to distrust folds that this review found arithmetically correct; and there is no backup of anything (RPO 65 days hot, none for cold).

**2. What is working well?** The fold chain: `candles_1m` equals `candles_1s` on 9,724/9,724 buckets, `mint_daily` matches raw on 15/15 mints and all 10 fields (its 09-29 `sum(trades)` equals the raw count exactly), `trader_pnl_daily` is bit-exact, slot coverage is 99.9 % with a largest gap of 8, late rows are p99 6 s, insert p95 is 106 ms with 0 delayed inserts, the AMT/RMT engine choices are right, the 1 s → 1 m chain and the Null-table backfill pattern are the canonical ClickHouse patterns, the ft-1 rehearsal of the re-sort is real and measured, and the program's 09-21 deploy already cut parts/h by 62 % and Blob GETs by 66 %.

**3. What is wrong with the existing proposed architecture?** It keeps object storage in the serving path through a two-table hot/cold split, a `Merge` view, a nightly copy and a late-row lane, to save a disk step that costs $68/month while Blob returns errors on 3 % of requests; it partitions the hot table by day, which on a mint-first key makes every part a granule to read; it adds three insert-triggered candle rungs and keeps a sixth rollup MV, so its own part-count target (< 60 k/day) is arithmetically unreachable (its fan-out alone is 155 k/day at 5 s); it judges forks after the fact and repairs them with tombstones and partition rebuilds although the evidence shows that loop has never closed on this system; it hash-partitions `holder_state` in a way that would create ~560 k parts/day; it keeps the gate/ledger machinery as the default path; and it bundles a FixedString boundary-encoding change across five services into the one migration that already needs a writer pause. Its audit also mis-attributes the 09-28/29 latency plateau to deletes (it was a query-text swap), states that no dedup token exists (one does, content-hashed), and describes the existing 1 s → 1 m chain as new.

**4. What should we keep?** The mint-first key with `signature` out of it; `ReplacingMergeTree(ingest_version, is_deleted)`; rollups as the authoritative answer for counters, fees, bounds and ATH; deterministic tokens and MV dedup; the flush contract with an alert; no mutations, partition-swap repair, the claim ledger; small tables at 512/1,024 with forced merges; `trader_pnl_daily.p_by_trader` and `creates.p_by_slot`; lane users, cancel-on-close, `<min>` constraints; backups before DDL; the observability contract; shard by chain, never by mint; replica only as an availability decision.

**5. What should we remove?** From the proposal: `trades_cold`, `trades_cold_staging`, the `Merge` view, the nightly hot→cold job, the old-partition-to-staging lane, the 5 m/15 m/1 h MV rungs, `mint_price_summary`, the hash partition on `holder_state`, the after-the-fact phantom judgement as the primary mechanism, the gate as the default read path, the FixedString re-encoding from Phase 3. From production: the `hot_cold` policy and the 45 GiB cache, the Blob re-seed, lightweight deletes, `ALTER UPDATE` claims, `idx_mint`/`idx_trader`, `watermark` inserts, the `DISTINCT` catalogue walk, the descending-deadline ladder, the two zero-result families, `processors_profile_log`, the 1,144 detached directories, the 9 empty tables.

**6. What should we change?** Partition trades, transfers and `candles_1m` by month on one local tier; add `trades_recent`; gate the live lane on Confirmed slot status; make tokens sequence-based and durable on every inserter; add INSERT timeouts, a spill queue and a preStop drain; extend `mint_daily` (lifetime, fee/exec-fee/priced/high/uniq); add `candles_1h` as a scheduled rollup and `formula_version` on every rung; repair by `REPLACE PARTITION` only; bind users to the profiles and tag every statement; deploy backups and then a replica; buy a P30 now and a 2 TiB disk by month 9-12.

**7. What architecture should we build instead?** Option B (§26, §28-37): one writer, one ClickHouse node on local Premium SSD, one month-partitioned mint-first `trades` with `trades_recent` beside it, four insert-triggered MV targets (1 s candles → chained 1 m, `mint_daily`, `trader_pnl_daily`, `trades_recent`), one scheduled 1 h rung, state tables tuned for point reads, a slot ledger fed by the stream, partition-swap repair, three lane users, Blob for backups and Parquet archive, Keeper + replica after the first restore drill, one database per chain when a second chain arrives.

**8. Why?** Every measured cost traces to four things: the sort key (98.8 % of trade bytes), part count on the read path (cost scales with parts touched, measured at 0.35 ms per part on the mint-first specimen), rows that should never have entered the serving table (forks, restart double-folds, next-day re-fills), and derived data repaired by mutation and re-read from object storage. The target fixes the first two with layout and partition choices measured on ft-1 and on prod's own mint-first table, the third at the ingest boundary where it is cheapest and provable, and the fourth by making derived data a pure function of confirmed rows with versioned formulas and atomic partition swaps. It removes object storage from the serving path because its measured benefit is $3/month of storage and its measured cost is a 3 % error rate, 25 ms per GET, a useless cache and a dust engine.

**9. What measurable improvement should we expect?** Reads 51-67 TB/day → < 6 TB; rows read per row returned 4,547x → < 50x; single-mint reads 8.7-20 M rows → ≤ 120 k; deadline kills ~2,100/day → < 10; SELECT p95 129 ms → < 40 ms and p99 948 → < 200 ms; 1 m chart 664 k → ~1-2 k rows; wallet page 9 M → < 50 k rows; Blob GETs 1.72 M/day → 0 from serving; parts/day ~300-700 k → ~200 k; mutations ~6,700/day → 0; trades on disk 283 → ~185 GiB; disk busy 65 % → < 25 %; rows dropped by the writer 5.7 M/week → 0; phantom rows 79-131/day → ~0; rollup answers refused 42 % → 0; RPO 65 d → 24 h.

**10. What is the migration path?** §40: Phase 0 backups + restore drill + alerts + engine proofs on a 24.8 lab + the Confirmed-lag measurement (1 week); Phase 1 users, rollup coverage, small-table rebuilds, cadence, hygiene (1-2 weeks, flags); Phase 2 ingestion contract with tokens, spill, drain, the Confirmed gate and `trades_recent` (1-2 weeks); Phase 3 P30 + the one 6-8 h online copy into the month-partitioned table with a ≤ 2 min writer pause and a `RENAME`/`EXCHANGE` rollback (1 day); Phase 4 derived tables beside the old ones, switched by flags (2-3 weeks); Phase 5 transfers, single tier, Blob retirement, archive (1-2 weeks); Phase 6 Keeper + replica after the restore drill; Phase 7 decommission.

**11. What are the biggest remaining risks?** The restore drill has never run on prod; the Confirmed-gate latency is unmeasured; token dedup through chained MVs on 24.8 non-replicated tables is verified in the source but not yet end-to-end on a 24.8 image; large open-month merges need P30 headroom and a backlog alert; the transfers writer is a source defect no storage change fixes; the raw retention requirement is a product decision that sets the disk line; and the node pool's cordon/surge behaviour can interrupt a copy, which the per-partition, verified, token-idempotent copy tolerates but a single-transaction cutover would not.
