# ClickHouse Deep Audit and Production Architecture Redesign

**Scope:** production ClickHouse `clickhouse-0` (namespace `trenchers`, cluster `franktrench-production`), the `pulse` database, the st-indexerd write path and the st-api / st-indexer read path.
**Evidence window:** 2026-09-30 12:50-13:20 UTC live system tables (24 h and 7 d windows), `ops.*` hourly rollups back to 2026-09-16, cumulative `system.events` since the 2026-08-26 restart, code at `solana-terminal` `origin/main` 99a7270df.
**Access used:** ops MCP `ch_query` as `ops_mcp_ro` (readonly=2), Prometheus, Azure CLI, repo manifests. `kubectl` is RBAC-denied for this identity on the prod namespace, so pod-level facts come from Prometheus/kube-state-metrics and the manifests.
**Convention:** every number below is measured unless marked **UNKNOWN** or **estimate**. Numbers from earlier audits are cited with their date and are only used where nothing fresher exists.

---

## A. Executive summary

The ClickHouse deployment is a single 4-vCPU node holding 1.76 billion trade rows (283 GiB) plus ~85 GiB of derived tables, with 60 % of trade bytes already tiered to Azure Blob. It works, but it is being used as a row store with the wrong sort key, the wrong part hygiene and the wrong repair mechanisms, and almost every "optimization" added over the last two months is compensating for those three root causes rather than fixing them.

What is wrong today, in order of measured cost:

1. **`pulse.trades` is sorted by `(slot, signature, event_index)` while 95 % of reads filter by `mint`.** One old mint touches 222 of 1,666 parts and 1,954 granules (~16 M rows); one 1-day-old mint with a `slot >=` bound still reads 1,254 granules (~10 M rows) because a bloom filter cannot cluster. Result: 49 TiB/day read for 147 M result rows (4,800x amplification), 2,800 deadline kills/day that burn 14 TiB before dying, and the raw `WHERE mint = ?` families alone are ~40 of the 49 TiB. The mint-first re-sort (migration 0092) was rehearsed on ft-1 on 09-19 (rows per read 20-250x lower, table 38 % smaller) and has never been applied to prod.
2. **Half of the trades table is the `signature` column** (142.7 GiB of 282 GiB, compression 1.02x) and another 19 % is `trader` (1.35x). No column except `block_time` has a codec. The 44 numeric columns compress at 1.1-1.35x because the sort order gives them no locality.
3. **Part churn is an order of magnitude above what the data needs, and nothing guards it.** Each trades flush fans out to five materialized-view targets, and ~20 small tables flush every 5 s regardless of size, giving ~470,000 new parts/day and ~200 GiB/day of merge writes for ~13 GiB of inserted data (OS write bytes confirm ~550 GB/day, 40x). Between 2026-09-26 12:00 and 2026-09-29 20:00 UTC one indexer pod ran with a ~1 s batch age (76k trades parts/day instead of 17k, merge bytes 21 → 43 GiB/day); it was invisible because no alert or contract checks the flush cadence.
4. **Blob holds 3,300 parts for 176 GiB, 1,067 of them under 10 MiB**, because (a) `prefer_not_to_merge=1` on the cold volume freezes whatever part shape reached it, (b) daily partitions plus history walks that write 2024-2026 rows create one tiny part per historical day (374 trade dust partitions, ~800 transfers dust partitions), and (c) heal lanes wrote 319 and 291 parts into two already-cold transfers days. On a mint-first key the number of parts becomes the read floor (transfers: 1,507 granules for one mint = one per part), so this dust is not cosmetic.
5. **Mutations are used as a work queue.** `txs_undecodable` receives 5,990 `ALTER ... UPDATE ... SETTINGS mutations_sync` per day as a redrive claim lock on a 7 MiB table (140k MutatePart events, 1,213 inactive parts). Candle repairs use lightweight `DELETE` (164/day, p50 5-6 s) which rewrites `_row_exists` across every part of the day partitions; during the 09-29 13:00-17:00 repair window SELECT p95 went from ~60 ms to 660-850 ms.
6. **The candles_1m table is rebuilt in place by DROP PARTITION + INSERT SELECT from Blob-resident trades**, 308 days/day, reading 3.46 G trade rows/day; the 1m table has 366 day-partitions and 637 parts for 4.7 GiB, and every trade insert fans a ~80-row part into it.
7. **Point lookups on small unpartitioned tables cost parts x 8,192 rows each**: `coverage` 219k calls/day x 54k rows, `creates` 124k x 68k, `holder_book_meta` 127k x 43k, `graduations` 116k x 35k, `mint_daily` 122k x 158k. That is ~2.5 TiB/day of reads returning ~0.2 rows per call, entirely because these tables sit at 8-46 parts with `index_granularity=8192`.
8. **Two write-side data-quality defects are structural:** `holder_state` (161 M rows, 22 % unmerged duplicates, 36 % zero-balance, no TTL, no partition, +240 M rows/month) and the transfers pipeline (live ingestion effectively dead 08-29..09-26, partially back at 1.5-4.7 M rows/day vs 8-17 M in August).
9. **Timeouts are a first-class workload**: 73k Code-159 in 7 days; 75 % of Azure bytes fetched in 7 days (6.65 of 8.9 TiB) belong to queries that were then killed at their deadline. `cancel_http_readonly_queries_on_client_close` is still 0 on prod.
10. **Operational safety gaps remain open**: no backups (sidecar never deployed, Blob soft-delete/versioning off), `max_server_memory_usage` 18.63 GiB on a 32 GiB node with 14 cgroup soft-limit breaches and 36 merge OOM aborts in 24 h, 848 `broken-on-start` detached part directories since 06-13, 9,025 `CANNOT_PARSE_INPUT` insert errors in 7 days from a source that never reaches `query_log`.

What should change (the target, §I): keep ONE ClickHouse node for now (the workload is 4 vCPU-bound on reads, not on ingest), but (1) re-sort trades mint-first with `signature` demoted out of the key and stored as `FixedString(64)`, (2) partition trades by month for anything older than 60 days and compact cold partitions to one part before they move, (3) make the writer size-and-age bound at 5-10 s with `deduplicate_blocks_in_dependent_materialized_views=1` and a deterministic insert token per (lane, chunk), (4) replace mutation-as-queue and lightweight-delete repair with versioned rows in `ReplacingMergeTree`/`AggregatingMergeTree` plus partition-swap repair, (5) build candles as a two-stage pipeline (1s from trades via MV; 1m/5m/15m/1h/4h/1d from 1s via MV chain, not from raw trades) with an explicit `open` candle served from memory, (6) move small lookup tables to `index_granularity` 256-1024 with forced merges, or out of ClickHouse for the 100k+/day point reads, (7) add the observability and alerts in §P, and (8) deploy backups before any of the above.

Expected, measured-basis improvement (details §T): trades read bytes 49 → ~4-6 TiB/day (rows per single-mint read 20-250x lower, ft-1 A/B replay), deadline kills 2,800/day → <50, Azure GETs 1.19 M/day → <100k, new parts 470k/day → <60k, merge writes ~200 GiB/day → <40 GiB, trades on disk 283 → ~170 GiB, SELECT p95 132 ms → <40 ms with p99 < 300 ms, and the 4 vCPU ceiling deferred by at least 12 months at 2x traffic.

Migration (§S) is seven phases; the only step that needs a maintenance window is the ~2 min `EXCHANGE TABLES` cutover after a 5-8 h online copy, and every phase has a flag or table-swap rollback.

---

## B. Current architecture

### B.1 Topology

```
Solana (Helius LaserStream gRPC, Processed commitment)
        │
        ▼
 st-indexerd (1 pod, Deployment, 20 Gi limit)  ── Redis (registry, bus) ── st-api / st-ws-server / st-botd
        │  HTTP :8123, user `trenchers` (default profile), clickhouse-rs 0.13
        │  INSERT RowBinary, one statement per flush, no async_insert
        ▼
 clickhouse-0  (StatefulSet, 1 replica, ClickHouse 24.8.14.39, no Keeper, no Replicated* tables, no Distributed)
   ├─ disk `default`  : local Premium SSD P20 512 GiB (fs 541 GB, 271 GB used = 50 %)
   │     pulse hot data 192.7 GiB + system logs 11.6 GiB + blob cache 48 GiB
   ├─ disk `blob`     : Azure Blob (account trenchchcold, container ch-cold, Hot tier), 175.8 GiB, 3,300 parts
   └─ disk `blob_cached`: LRU file cache in front of blob, 48.3 GB resident / 13.6k files
 storage policies: default = [default]; hot_cold = [default (move_factor 0.1)] → [cold = blob, prefer_not_to_merge=1, perform_ttl_move_on_insert=0]
 readers: st-api (interactive lane), st-indexer (background lane), ops MCP (ops_mcp_ro, readonly=2), hourly ops rollup CronJob → ops.*
```

Node, VM size, IOPS/bandwidth ceilings, cost: see §B.3 (infra inventory).

### B.2 Server configuration that matters

| Setting | Value | Note |
|---|---|---|
| version | 24.8.14.39 | LTS; 24.12/25.3 add lightweight-update, better projections, `_part_offset`, faster FINAL |
| uptime | 35.2 d (since the P20 expand on 08-26) | |
| `max_server_memory_usage` | 18.63 GiB | node has 33.6 GB; cgroup soft limit 16.76 GiB breached 14x/24 h; 36 merge aborts (Code 241) in 24 h |
| mark cache | 2 GiB, **full** (7.07 M mark files) | 213k+200k bloom marks + 112k x2 trades marks |
| uncompressed cache | 0 (disabled) | fine for this workload |
| filesystem (blob) cache | 48.3 GB used | max_size from storage.xml: see §B.3 |
| `background_merges_mutations` pool | 64 | on 4 vCPU |
| `max_concurrent_queries_for_user` | 56 (default profile) | interactive 24, background 4 |
| `max_execution_time` | default 600 s (max 1800); interactive 30 s; background 300 s; app sends 11-15 s per query | |
| `max_memory_usage` | default 4 GB (constraint max 4.5 GB); interactive 1.5 GB; background 400 MB | `max_memory_usage_for_user` 12 / 6 / 1.5 GB |
| `max_rows_to_read` / `max_bytes_to_read` | interactive 40 M rows / 2 GiB; background 120 M rows / 8 GiB | 18k Code-158 and 24k Code-307 kills in 7 d |
| `cancel_http_readonly_queries_on_client_close` | **0** | killed clients leave queries running to their deadline |
| `deduplicate_blocks_in_dependent_materialized_views` | 0 | MV targets re-fold every replayed block |
| `non_replicated_deduplication_window` | 1000 on trades/candles/rollups; 0 elsewhere | only byte-identical blocks dedup |
| `old_parts_lifetime` | 480 s | inactive bytes small today (108 MiB on trades) |
| `parts_to_delay_insert` / `parts_to_throw_insert` | 1000 / 3000 | Blob dust partitions reached 293-319 parts |
| `min_age_to_force_merge_seconds` | 0 | nothing forces small-table parts to collapse |
| `ttl_only_drop_parts` | 1 on the big tables | correct |
| `merge_with_ttl_timeout` | 14,400 s | one TTL move pass per table per 4 h |

### B.3 Infra inventory (node, disk, blob, cost)

_(filled from the infra inventory; see §B.3 table below)_

Source: Azure CLI (sub owning `franktrench-production`), Prometheus node-exporter/kube-state-metrics/ClickHouse exporter, Azure Cost Management (30 d, INR converted at 95.97 INR/USD). Full detail with commands: `architect/evidence/clickhouse-2026-09-30/audit-infra.md`.

| Item | Value |
|---|---|
| AKS | `franktrench-production`, Free tier (no SLA), cluster and 8/9 node pools in `provisioningState: Failed` (older than the 14-day activity log) |
| Node pool | `chpoole4`: 1 x **Standard_E4ps_v6** (4 vCPU Arm64, 32 GB), no zone, no autoscaler, taint `workload=clickhouse`, OS disk P10 |
| VM ceilings | uncached 6,400 IOPS / 212 MB/s; cached 18,000 IOPS / 250 MB/s; NIC 12.5 Gbps |
| Pod | `clickhouse-0`, image 24.8.14.39, requests 2 CPU / 24 Gi, limits 4 CPU / 24 Gi, 1 container (no backup sidecar), 0 restarts, up 35.25 d |
| CPU (7 d) | min 0.52 / avg 1.43 / p95 2.28 / max 3.58 cores; 60 h plateau at 2.0-2.5 cores 09-27..09-29 |
| Memory (7 d) | working set avg 21.4 GiB, **max 23.51 GiB = 98 % of the 24 Gi limit** (RSS ~5.4 GiB; the rest is page cache); ClickHouse `MemoryTracking` max 18.99 GB of the 20 GB cap |
| Data disk | Azure managed disk `clickhouse-data-restored`, **Premium SSD v1 P20 512 GiB, 2,300 IOPS / 150 MB/s**, host caching ReadOnly, no bursting, static PV (Retain); the 45 Gi Blob cache shares it |
| Disk actuals (7 d, device sdb) | IOPS avg **2,010** / p95 3,313 / max 7,366; throughput avg **140 MB/s** / p95 243 / max 350 MB/s (reads 135 MB/s, writes 5.3 MB/s); utilisation avg **65 %** / p95 87 % / max 99 %; **47 % of 5-min samples above the 150 MB/s provisioned cap** (served from the host read cache); 81.6 TB read + 3.2 TB written in 7 d |
| Disk growth | 4.16 GB/day (14 d), 4.88 GB/day (7 d), 5.55 GB/day (last 4 d, accelerating); `move_factor` eviction line in ~44 days (~2026-11-13) |
| Blob `trenchchcold/ch-cold` | 188.8 GB, 65,699 blobs, Hot tier, Standard_LRS, +0.83 GB/day; 30 d: 50.8 M transactions, **74.7 TB egress** (0.7 TB/day baseline, 4.3-6.4 TB/day storm 09-08..09-18, 1.9-2.7 TB/day 09-27..29), 1.58 M NetworkError responses (3.1 %), 43 throttles; soft delete OFF, versioning OFF, no lifecycle policy, firewall Allow, shared-key auth |
| Network | pod rx avg 18.9 MB/s (max 116), 11.5 TB/7 d (Blob reads); tx 0.19 MB/s |
| Backups | **none usable**: no vault, no disk backup, no `ch-backups` container, sidecar not deployed (StatefulSet gen 12 = observed 12), two ad-hoc snapshots (2026-07-27 pre-P20 and 2026-06-15 origin). RPO = 65 days |
| Keeper / replication | none; no Replicated*/Distributed tables |
| Cost (30 d) | VM $176 + P20 $81 + OS disk $24 + egress $53+$11 + Blob $25 (read ops $22, storage $3) + snapshots $7.5 ≈ **$377/month** |

The disk, not CPU or memory, is the saturated resource: the node is reading 11.7 TB/day from a 150 MB/s disk and surviving on the VM host cache. That is the physical reason the 11-15 s deadlines are hit.

---

## C. Current data model (table by table)

Sizes from `system.parts` (active parts) on 2026-09-30 12:55 UTC. "ratio" = uncompressed / compressed.

### C.1 Fact tables

| Table | Engine | Partition | ORDER BY | TTL | Rows | On disk | ratio | Parts (hot/blob) | Partitions |
|---|---|---|---|---|---|---|---|---|---|
| `trades` | ReplacingMergeTree(block_time) | toYYYYMMDD(block_time) | (slot, signature, event_index) | 60 d → cold | 1,757.6 M | 283.1 GiB (144.7 hot + 138.4 blob) | 1.85 / 1.71 | 300 / 1,365 | 56 / 451 |
| `transfers` | ReplacingMergeTree(block_time) | day | (mint, slot, signature, event_index) | 30 d → cold | 387.9 M | 38.7 GiB (1.35 hot + 37.4 blob) | 2.73 / 2.41 | 96 / 1,935 | 30 / 859 |
| `trades_unpriced` | ReplacingMergeTree | day | (reason, mint, slot, signature, event_index) | 30 d delete | 29.7 M | 2.82 GiB | 2.46 | 109 | 29 |
| `holder_state` | ReplacingMergeTree(ver) | none | (mint, owner) | none | 161.4 M | 8.72 GiB | 2.19 | 18 | 1 |
| `wallet_transfers` | ReplacingMergeTree | day | (owner, slot, signature, event_index) | hot_cold | 9.4 k | 1.2 MiB | | 83 | 62 |
| `quote_price_log` | MergeTree | month | (mint, ts) | | 2.35 M | 60 MiB | 4.0 | 10 | 1 |
| `fee_claims` | MergeTree | none | (claimer, block_time, signature, event_index) | | 625 k | 57 MiB | 2.25 | 9 | 1 |

### C.2 Aggregates (materialized-view targets)

| Table | Engine | Partition | ORDER BY | TTL | Rows | On disk | Parts | Fed by |
|---|---|---|---|---|---|---|---|---|
| `candles_1s` | AggregatingMergeTree | day | (mint, ts) | 30 d | 192.9 M | 12.9 GiB | 169 / 32 partitions | `candles_1s_mv` ← trades |
| `candles_1m` | AggregatingMergeTree | day | (mint, ts) | 365 d | 69.5 M | 4.74 GiB | 637 / 366 partitions | `candles_1m_mv` ← trades; `candles_1m_backfill_mv` ← Null |
| `mint_daily` | AggregatingMergeTree | month | (mint, day) | none | 6.6 M | 1.68 GiB | 46 / 19 | `mint_daily_mv` ← trades; backfill MV ← Null |
| `trader_pnl_daily` | AggregatingMergeTree | month | (mint, trader, day) | 90 d | 146.7 M | 10.25 GiB | 20 / 2 | `trader_pnl_daily_mv` ← trades |
| `mint_price_summary` | AggregatingMergeTree | tuple() | mint | none | 2.37 M | 131 MiB | 8 | `mint_price_summary_mv` ← trades |

### C.3 Entity / state tables (point-lookup workload)

| Table | Engine | ORDER BY | Rows | On disk | ratio | Parts | Reads/day | Rows read per call |
|---|---|---|---|---|---|---|---|---|
| `creates` | RMT | mint (PARTITION BY tuple()) + projection p_by_creator | 4.18 M | 1.17 GiB | **0.95** | 14 | 186.6 k | 67.7 k |
| `token_card` | RMT | (chain, mint) | 2.52 M | 576 MiB | 1.46 | 12 | 175.7 k | 8.5-37 k |
| `coverage` | RMT | mint | 2.47 M | 150 MiB | 1.24 | 8 | 238.0 k | 54.5 k |
| `holder_book_meta` | RMT | mint | 2.11 M | 124 MiB | 1.41 | 10 | 162.2 k | 42.5 k |
| `graduations` | RMT | mint (tuple()) | 332 k | 47 MiB | 1.09 | 9 | 144.5 k | 34.6 k |
| `cohorts` | RMT | mint | 4.22 M | 2.05 GiB | **1.13** | 12 | 25.3 k | 36.9 k |
| `holder_snapshots` | RMT | (mint, ts) | 1.59 M | 453 MiB | 2.75 | 9 | 45.8 k | 49.6 k |
| `wallet_links` | RMT | wallet | 3.42 M | 276 MiB | 1.22 | 8 | 14.2 k | 62.6 k |
| `pools` | RMT | (mint, venue, pool) | 469 k | 45 MiB | 1.62 | 9 | 730 | |
| `mint_price_summary` | AMT | mint | 2.37 M | 131 MiB | 1.06 | 8 | 41.2 k | 51.7 k |
| `slot_expected` | RMT | (slot, writer_epoch), day partitions | 6.33 M | 79 MiB | 2.51 | 51 / 22 | | |
| `exec_fee_inflated`, `dex_checked`, `programs_undecoded`, `txs_undecodable`, `ingest_breaks`, `shed_ranges`, `watermark`, ledgers | RMT/MergeTree | various | small | < 350 MiB total | | | | |

`txs_undecodable`: 12.4 k rows / 6.9 MiB with **29 active and 1,213 inactive parts** (mutation-as-queue, §E.4).

### C.4 Schema observations (types, codecs, nullability)

Measured on `pulse.trades` (`system.columns`, whole table 282 GiB):

| Column | Type | Codec | Compressed | Share | ratio | Verdict |
|---|---|---|---|---|---|---|
| `signature` | String (88-char base58) | none | 142.7 GiB | **50.6 %** | 1.02 | Store as `FixedString(64)` raw bytes (-27 % bytes, no entropy loss); demote out of the sort key; keep for dedup/tape via `sig_hash UInt64` in the key |
| `trader` | String (44-char base58) | none | 54.4 GiB | 19.3 % | 1.35 | `FixedString(32)` raw (-27 %); under a mint-first key it compresses further (same traders cluster per mint) |
| `mint` | String | none | 12.1 GiB | 4.3 % | 6.06 | `FixedString(32)` or `LowCardinality` is NOT appropriate (1 M+ mints); mint-first key makes it near-free (RLE) |
| `token_amount_raw`, `real_*_reserves`, `sol_amount_lamports`, `virtual_*` | UInt64 | none | 55.5 GiB | 19.7 % | 1.09-2.6 | add `CODEC(T64, ZSTD(1))` or `Delta` where monotone per mint (reserves); expect 1.5-3x on reserves under mint ordering (ft-1 measured whole-table -38 % from ordering alone) |
| `fee_lamports`, `creator_fee_lamports`, `buyback_fee_lamports`, `network_fee_lamports`, `counted_tip_lamports`, `router_fee_gross_lamports` | UInt64 | none | 7.9 GiB | 2.8 % | 3-20 | mostly zero/repeated: `T64`+ZSTD fine |
| `creator`, `pool` | String | none | 3.4 GiB | 1.2 % | 6-6.5 | FixedString(32); pool could be `LowCardinality` per-partition (few hundred k pools) — measure first |
| `event_index` | Int32 | none | 1.6 GiB | 0.6 % | 3.9 | `UInt16` + T64 (max seen 3-4 digits) |
| `ingest_time` | DateTime64(3) MATERIALIZED | none | 0.97 GiB | 0.3 % | 13.5 | add DoubleDelta |
| `block_time`, `slot` | DateTime64(3) DoubleDelta; UInt64 | | 0.55 GiB | 0.2 % | 47-49 | correct; under mint-first ordering slot stays Delta-friendly within a mint |
| `quote_*` (UInt128 x2, Float64 x2, String x2, UInt8) | | none | ~0.1 GiB | ~0 | 12-57 | sparse; keep, add ZSTD; UInt128 reserves could be UInt64 with overflow flag — measure max |
| `ohlc_main`, `ohlc_side_pool`, `tx_index`, `token_decimals*` | UInt8/UInt32 | none | 0.3 GiB | | | fine |
| `side`, `ix_name`, `venue`, `quote_trust`, `token_decimals_source` | LowCardinality(String) | | 2.4 GiB | 0.9 % | 1.6-3 | `Enum8` would save the dictionary per part (10k+ parts) but LowCardinality is acceptable |

Nullable: none on the hot tables (good). `txs_undecodable.redriven_at` is `Nullable(DateTime64)` and is the target of the mutation queue. Float64 is used for prices and `quote_usd`/`sol_usd` (fine for OHLC; `Decimal` not needed because candle math is ratio-based and already Float64 in the MVs).

Other tables: `creates` compresses at 0.95x (JSON `uri`/`name`/`symbol` text dominates; ZSTD(3) would help but the 1.17 GiB is not the problem, the 14-part point lookups are). `cohorts` at 1.13x (2 GiB) has array/detail text columns; worth `ZSTD(3)`.

---

## D. Workload analysis

### D.1 Ingestion (query_log, 24 h to 2026-09-30 13:00 UTC)

| Writer | Inserts/day | Cadence | Rows per insert (avg / p50 / max) | Rows/day | Insert p50 / p95 |
|---|---|---|---|---|---|
| trades `writer=live lane=live` | 40,090 (24 h mix; 17.3k/day at the current 5 s cadence) | 5.0 s now; 1.1-1.4 s on 09-26..29 | 1,373 / 461 / 6,058 in the mixed window; ~2,500 avg now (written_rows incl. MV fan-out) | ~19.4 M trade rows land (18.2 M on 09-29) | 64 / 105 ms |
| trades `lane=mixed` | 448 | | 868 / 386 | 0.39 M | 65 / 136 ms |
| trades old-partition lanes (`gap_heal`, `catch_up`, `restart_replay`) | 22 | | 11-4,124 | 0.04 M | |
| transfers | 17,877 | 4.8 s | 356 / 246 / 5,000 | 6.4 M | 3 / 8 ms |
| holder_state | 17,573 | 4.9 s | 2,228 / 218 / 76,727 | 39.2 M (8 M/day new rows after RMT) | / 14 ms |
| trades_unpriced | 17,874 | 4.8 s | 59 | 1.05 M | |
| pools, quote_price_log, holder_book_meta, token_card, slot_expected, creates, watermark, cohorts | 12-17.9 k each | 4.8-7 s | 1-289 | small | 2-7 ms |
| fee_claims, wallet_links, coverage, exec_fee_inflated, graduations, shed_ranges, ingest_breaks, dex_checked, holder_snapshots | 2-9.6 k each | | 1-12 | tiny | |
| candles_1m re-seed (`INSERT INTO candles_1m_backfill_null SELECT ... FROM trades`) | 308 | ~every 4.7 min | 3.7 M written / 11.2 M read | 1.15 G rows written | 9 s each |
| **Total** | **286,894 inserts/day (3.3/s)** | | | **1.26 G written rows/day incl. MV targets** | p50 2 ms, p95 69 ms, p99 101 ms |

Observations:

- The 24 h window straddles two writer behaviours. Since 2026-09-29 ~20:00 UTC (pod 10.224.0.106) the live lane flushes every 5.0 s (gap p25-p90 = 4.97-5.02 s, ~2,450-2,800 rows per insert, ~17.3k inserts/day): the `CH_WRITER_MAX_BATCH_AGE_MS=5000` contract holds. From 2026-09-26 12:00 to 2026-09-29 ~20:00 the pods at 10.224.0.106/0.100 flushed every 1.1-1.4 s (18-19k inserts per 6 h, 550-930 rows each), which is the 76k trades parts/day seen in `ops.ch_parts_hourly` for 09-27..29. The code default for the batch age is 1000 ms and the manifest says 5000; whichever build/env produced the 1 s cadence, the point for the design is that **the flush contract is not enforced or alerted** and a 4x part-rate regression ran for 3.3 days unnoticed.
- Every trades insert also produces one part in each of `candles_1s`, `candles_1m`, `mint_daily`, `trader_pnl_daily`, `mint_price_summary` (40.7-42.2k NewPart/day each): a 5-table fan-out per flush.
- No `async_insert`; no `insert_deduplication_token`; `deduplicate_blocks_in_dependent_materialized_views=0`; `non_replicated_deduplication_window=1000` drops only byte-identical blocks. Measured duplicates surviving in the raw table on 09-29: 0.16 % (18,209,161 rows vs 18,179,235 unique keys) — small in the raw table because RMT merges collapse them, but every duplicate block that reaches an additive MV target was folded twice.
- `watermark` (a 5-row ledger) receives 16,435 single-row inserts/day → 19.7k RemovePart/day: a heartbeat implemented as a MergeTree insert.
- Insert latency is healthy (p95 69 ms) and `DelayedInserts`/`RejectedInserts` are 0 / 3 since 08-26, so ingestion is not the bottleneck; part churn and merge write amplification are the cost.

### D.2 Query workload (24 h)

| Class | Count/day | Read | Result rows | Amplification | p50 / p95 / p99 |
|---|---|---|---|---|---|
| SELECT finished (user `trenchers`) | 1,457,337 (16.9/s) | 49.12 TiB / 704.7 G rows | 147 M | 4,794x rows | 7 / 132 / 879 ms |
| SELECT killed while running | 2,915 | 14.24 TiB / 126 G rows | 0 | ∞ | 15.0 s / 60 s / 60 s |
| SELECT rejected before start | 7,010 | | | | Code 164 (6,843) |
| INSERT | 286,894 | | 1.26 G written | | 2 / 69 / 101 ms |
| ALTER | 6,383 | | | | 5,990 = `txs_undecodable` UPDATE; 308 = `candles_1m DROP PARTITION` |
| lightweight DELETE | 130 | | | | p50 5.0 s, p99 10.1 s |
| ops MCP | 202 | 0.16 TiB | | | |

Day-over-day (7 d of `query_log`): 62.5 / 72.9 / 66.3 / 69.8 / **107.1** / **98.9** TiB read on 09-24..09-29 (the two heavy days coincide with the candles_1m re-seed reaching Blob-resident days and the 09-29 lightweight-delete window), select p95 73 → 586 → 463 ms on those days, timeouts 1,670-2,445/day every day.

Lane split over 7 days (`ops.ch_query_shapes_hourly`):

| Lane | Outcome | Calls | Read | Azure bytes |
|---|---|---|---|---|
| background (st-indexer) | finished | 8.31 M | 423.5 TiB | 2.22 TiB |
| background | **timeout** | 14,228 | 59.7 TiB | **6.65 TiB** |
| interactive (st-api) | finished | 1.90 M | 29.3 TiB | 0 |
| unlaned | finished | 2.70 M | 23.8 TiB | 0 |
| unlaned | error | 7,849 | | (Code 164 class) |
| interactive | timeout / read_limit | 381 / 543 | 2.5 TiB | |

86 % of bytes are the indexer talking to itself (counter rebuilds, ATH seeds, exec-fee, coverage probes). Interactive traffic is 5.5 % of bytes and never touches Blob.

### D.3 Top query families by bytes (24 h; see §F for the redesign of each)

| # | Family (normalized hash) | Calls | Read | Rows/call | Result rows | p95 | Errors |
|---|---|---|---|---|---|---|---|
| 1 | raw counters scan `count/countIf/sum(...) FROM trades WHERE mint=? [AND slot>=?]` (1980060604353290175) | 16,645 | 16.87 TiB | 8.7 M | 14,548 | 15.0 s | 2,097 timeouts |
| 2 | same family, second text variant (9599371870107165099) | 5,740 | 7.54 TiB | 20.8 M | 5,234 | 14.0 s | 506 |
| 3 | exec-fee sum `sum(network_fee+counted_tip+router...) FROM trades WHERE mint=?` (4173943633693313223) | 7,255 | 6.27 TiB | 17.1 M | 7,249 | 1.3 s | 6 |
| 4 | per-mint trade classification (price from reserves, `GROUP BY mint`) (6915726780342715240) | 495 | 5.50 TiB | 55 M | 15,808 | 39 s | 1 |
| 5 | exec-fee variant with slot bound (11405674566686903450) | 19,816 | 3.50 TiB | 1.8 M | 19,727 | 0.4 s | 89 |
| 6 | `min(slot), max(slot), count() FROM trades WHERE mint=?` (6421796252461947740) | 4,797 | 3.80 TiB | 16.5 M | 4,790 | 1.2 s | 7 |
| 7 | trade tape page (`signature, ts, side, trader ... FROM trades WHERE mint=? ...`) (9667143818541094294) | 431 | 2.25 TiB | 36 M | 66,747 | 3.8 s | 15 |
| 8 | `min(slot) FROM trades WHERE mint=?` (2047730818414740887) | 2,452 | 1.94 TiB | 16.4 M | 2,452 | 1.9 s | 0 |
| 9 | `creates FINAL WHERE block_time window AND (slot,mint) > ...` paging (1791188618526584210) | 6,839 | 1.80 TiB | 4.2 M | 1.37 M | 1.1 s | 0 |
| 10 | buyers union (`trades UNION ALL trades_unpriced WHERE mint=? AND slot BETWEEN`) (11105056517820972097) | 19,166 | 1.56 TiB | 1.3 M | 345 k | 0.8 s | 0 |
| 11 | ATH `maxIf(price ...) FROM trades WHERE mint=?` (15715532394523269787) | 1,989 | 1.02 TiB | 9.9 M | 1,941 | 4.3 s | 48 (Code 158/307) |
| 12 | wallet PnL per trader (12387632361329935540 + 10649137807794576389 + 11641764741932642024) | 2,539 | 1.39 TiB | 4.5 M | 6.4 M | 2.5 s | 39 |
| 13 | `mint_daily` counters point reads (16343612425245415784, 13466350975193384584) | 122,154 | 0.97 TiB | 158 k | 122 k | 30-40 ms | 3 |
| 14 | `coverage WHERE mint=? ORDER BY updated_at DESC LIMIT 1` | 219,573 | 0.60 TiB | 54.5 k | 46,660 | 7 ms | 0 |
| 15 | `count() FROM trades WHERE mint IN (...) AND toYYYYMMDD(block_time)=?` (5121043846851595349) | 494 | 0.50 TiB | 18.4 M | 494 | 0.9 s | 0 |
| 16 | `token_card` paging `DISTINCT mint ... mint > ? LIMIT` (16256084089101632651) | 9,364 | 0.47 TiB | 1.0 M | 18.7 M | 0.3 s | 0 |
| 17 | `creates WHERE mint=? LIMIT 1` | 124,014 | 0.40 TiB | 67.7 k | 10,405 | 11 ms | 0 |
| 18 | `holder_book_meta WHERE mint IN (?) ... LIMIT 1 BY mint` | 127,221 | 0.28 TiB | 42.5 k | 74,773 | 15 ms | 4 |
| 19 | mint classification per day (`multiIf(post_price_sol ...) GROUP BY mint`) (4017208419281903905) | 314 | 0.28 TiB | 4.4 M | 4.8 M | 17.5 s | 0 |
| 20 | `holder_state` owners-per-mint (`argMax(tuple(boot_epoch,balance),ver) ... mint IN`) (5490166259359471156) | 2,841 | 0.26 TiB | 1.6 M | 197 k | 0.3 s | 5 |

Families 1-8, 11, 15 are all "one mint on a slot-sorted table" and sum to ~46 TiB/day. Families 13, 14, 17, 18 are point lookups paying the parts x granularity floor (~2.3 TiB/day for ~250 k result rows).

### D.4 Partition age of reads (`ops.v_ch_partition_age_daily`, 7 d average)

| Table | 0-1 d | 2-7 d | 8-30 d | 31-60 d | 61-180 d | >180 d |
|---|---|---|---|---|---|---|
| trades | 3-5 % | 6-7 % | 22-24 % | 28-29 % | **34-38 %** | 2 % |
| transfers | 0.4 % | 1 % | 2-4 % | 5-6 % | 20-22 % | **68-72 %** |

Two thirds of trades partition touches are older than 30 days and 34-38 % are on Blob-resident partitions. Transfers reads touch the >180 d dust partitions 70 % of the time (every mint read walks ~800 tiny historic partitions).

### D.5 Data shape facts that drive the design

- 86,884 mints traded on 09-29; trades per mint p50 7, p90 256, p99 3,656, max 217,599; 199 mints (0.2 %) hold 26.5 % of rows; 55 % of mints have < 10 trades.
- 18.2 M trades/day = 17.26 M transactions (1.055 events per tx); 719 k distinct traders/day; 71 % of rows carry a `pool`; 5.3 % have a non-SOL quote.
- 1.6 M rows/day are diverted to `trades_unpriced` (`dust` on meteora_damm_v2 and pump.fun ≈ 90 %).
- ~370 rows/day come from skipped (forked-out) slots at Processed commitment (F-ID in `architect/redesign/FINDINGS.md`); 212,108 `slot_missing_rows` breaks are open and mislabel those.
- `holder_state` receives ~8 M rows/day for ~55 k mints/day, keeps zero-balance owners, and has no TTL.
- Trades row width on disk is rising: 165 B/row (Aug) → 213 B/row (09-30) as `quote_*`, `pre/post_price_sol`, `tx_index`, `ohlc_*` columns filled in.

---

## E. Storage analysis (parts, partitions, merges, disk)

### E.1 Disk accounting (2026-09-30)

| Location | Bytes | Composition |
|---|---|---|
| `default` (P20, fs 541 GB) | 271 GB used (50 %) | pulse hot parts 192.7 GiB + system logs 11.6 GiB (query_log 6.9, processors_profile_log 2.8, part_log 1.1, trace_log 0.45) + blob LRU cache 48.3 GB + inactive parts ~0.7 GiB |
| `blob` (Azure Hot) | 175.8 GiB, 3,300 parts | trades 138.4 GiB / 1,365 parts / 451 partitions; transfers 37.4 GiB / 1,935 parts / 859 partitions |
| `system` db | 11.55 GiB | `query_log` 24 M rows / 7 d; `processors_profile_log` 150 M rows (can be disabled) |

### E.2 Parts and partitions

| Table | Active parts | Partitions | p50 parts/partition | Worst partition | Compact vs wide |
|---|---|---|---|---|---|
| trades hot | 300 | 56 | 4-8 | 20260920: 12; 20260929: 15 | 96 parts < 10 MiB; 47 parts > 1 GiB hold 104 GiB |
| trades blob | 1,365 | 451 | 1 (dust) | 20260713: 293; 20260816: 80 (+ 6 hot); 20260815: 19 (+ 2 hot) | **1,067 parts < 10 MiB (0.39 GiB total)**; 23 parts > 1 GiB hold 56 GiB |
| transfers blob | 1,935 | 859 | 1 (dust) | 20260825: **319**; 20260827: 291 | |
| candles_1m | 637 | 366 | 1-2 | 8 | all compact |
| candles_1s | 169 | 32 | 3-12 | 12 | |
| txs_undecodable | 29 (+1,213 inactive) | 10 | | | mutation churn |
| server-wide | 7,284 active, 4,518 outdated | | | `MaxPartCountForPartition` 319 | 10,262 compact / 1,540 wide |

Partition pruning: the day key is only useful for TTL moves/drops and for the few slot/time-window readers; mint-keyed reads get `Partition: Condition true 1666/1666` (EXPLAIN, §F.1). Day partitions on a 60-day hot window are fine; day partitions on Blob for 15 months are what creates 451 + 859 partitions. History walks that insert 2024-2026 rows create one partition per historical day (374 day-partitions holding 141,083 rows in total).

### E.3 Merge behaviour (part_log, 24 h)

| Table | NewPart/day | MergeParts/day | Bytes inserted | Bytes merged (written) | Write amp | Max merge |
|---|---|---|---|---|---|---|
| trades | 40,768 | 11,614 | 4.24 GiB | 29.3 GiB | 6.9x (hot only) | 21.7 s |
| candles_1m | 42,219 | 18,325 | 3.73 GiB* | 22.0 GiB | 5.9x | 1.1 s |
| candles_1s | 40,833 | 15,907 | 1.03 GiB | 14.6 GiB | 14x | 4.2 s |
| trader_pnl_daily | 40,737 | 17,143 | 1.26 GiB | 19.2 GiB | 15x | 2.1 s |
| mint_daily | 40,737 | 15,142 | 1.05 GiB | 14.9 GiB | 14x | 0.7 s |
| mint_price_summary | 40,802 | 18,541 | 234 MiB | 12.8 GiB | **55x** | |
| slot_expected | 17,251 | 15,559 | 20 MiB | 13.8 GiB | **690x** | |
| holder_book_meta | 17,868 | 13,598 | 54 MiB | 14.8 GiB | **274x** | |
| quote_price_log | 17,874 | 12,710 | 67 MiB | 12.7 GiB | 190x | |
| creates | 16,938 | 11,885 | 56 MiB | 11.0 GiB | 197x | |
| fee_claims | 9,594 | 6,983 | 20 MiB | 6.1 GiB | 300x | |
| token_card | 17,778 | 7,929 | 122 MiB | 6.9 GiB | 57x | |
| trades_unpriced | 19,102 | 8,413 | 190 MiB | 10.9 GiB | 57x | 28 merge errors |
| holder_state | 17,573 | | 2.07 GiB | | | |
| **all pulse.*** | **~470 k** | **~200 k** | **~13 GiB** | **~200 GiB** | **~15x** (OS write bytes: 550 GB/day since 08-26 = 40x incl. mutations, TTL moves, logs) | |

\* candles_1m "inserted" includes the re-seed; the live MV inserts are ~80 rows each.

The write amplification on the small state tables (100-700x) is the cost of inserting 1-300 rows every 5 s into tables that are then merged repeatedly up to their full size; the fix is either larger batches (10-30 s for state tables), `min_age_to_force_merge_seconds` with a target part count, or moving these tables out of the 5 s flush cadence entirely.

### E.4 Mutations

| Table | Mutations | Pattern | MutatePart events/day | Effect |
|---|---|---|---|---|
| `txs_undecodable` | 5,990/day | `ALTER TABLE ... UPDATE redriven_at = now64(3), redrive_outcome = 'claimed:<uuid>' WHERE venue=? AND window_start=? AND redriven_at IS NULL SETTINGS mutations_sync=?` | 140,087 | a distributed-lock pattern on top of mutations; 1,213 inactive parts; 1,059 s/day of ALTER time |
| `candles_1s` | 100/day (09-29) | lightweight `DELETE ... WHERE mint IN (...) AND ts range` (`UPDATE _row_exists = 0`) | 11,223 (853 GiB of hard-linked part size) | rewrites the `_row_exists` column for every part in the touched day partitions |
| `candles_1m` | 100/day + 64 `DELETE` | same, owner-fenced via `candle_repair_owner` subquery | 41,106 (309 GiB) | SELECT p95 660-850 ms during the 09-29 13:00-17:00 window vs 40-220 ms otherwise |
| `mint_daily`, ledgers | 35 (Aug) | `DELETE WHERE day = ...` | | historical, fine |

`MutationTotalParts` 1.14 M with 98 % untouched since 08-26: every mutation is evaluated against every part of the table.

### E.5 TTL and tiering behaviour

- `trades`: `TTL block_time + 60 d TO VOLUME 'cold'`; parts move individually when their max `block_time` expires, so partitions 20260815/16 currently straddle both disks (19 blob + 2 hot; 80 blob + 6 hot).
- `prefer_not_to_merge=1` on cold: correct for cost (stops the 79 GiB/week Blob rewrite seen in July) but it freezes whatever shape the parts had when they moved; the 293-part 20260713 and 319-part transfers 20260825 partitions are permanent until an explicit `OPTIMIZE ... FINAL`.
- Old-partition writers (heal lanes) that insert rows dated in the cold window create a hot part that moves to Blob within the next TTL pass (`perform_ttl_move_on_insert=0`), one tiny part at a time → dust.
- `transfers` TTL is 30 d to cold although migration 0040 intended 60 d (never applied).
- `candles_1s` 30 d delete, `candles_1m` 365 d delete, `trader_pnl_daily` 90 d delete, `trades_unpriced` 30 d delete: all `ttl_only_drop_parts=1`, drops are cheap. `holder_state`, `mint_daily`, `cohorts`, `coverage`, `token_card`, `holder_snapshots`, `creates`: **no TTL**.

### E.6 Blob and cache

- 24 h: 1.19 M `AzureGetObject`, 2.29 TiB from Azure, 3.59 TiB served from the 48 GB LRU cache (61 % cache hit by bytes on Blob-resident data), 16,919 queries touched Blob.
- 7 d: 8.9 TiB from Azure, **6.65 TiB of it inside queries that then timed out**.
- Cost: Hot-tier GETs at ~$0.0004/10k → ~$1.5/month; storage ~$3-4/month. Blob is not a cost problem; it is a latency problem (each GET ~25 ms init + ~5 ms/read, measured 09-18) and a cache-pollution problem (417 GB evicted since 08-26).

### E.7 Headroom

- Data disk: 271 GB used of 541 GB. Hot data grows ~3.3 GiB/day (trades) + ~0.3 GiB/day (holder_state) + ~0.2 GiB/day (trader_pnl) + ~0.5 GiB/day (candles) - TTL drops ≈ net +2.5-3 GiB/day → 50 % → 80 % in ~55 days without intervention. The re-sort needs a full copy of hot trades (145 GiB) plus merge scratch: **book 160-180 GiB free = do it before the disk passes 60 %**, or after compacting/tiering.
- Memory: server cap 18.63 GiB on a 32 GiB node, 5.7 GB resident; merge OOMs (36/day) and cgroup soft-limit breaches (14/day) come from concurrent 4 GB-cap queries + merges, not from steady state.
- CPU: load average 1-2 on 4 vCPU, but 103,367 s of SELECT wall time/day = 1.2 cores busy on reads alone plus merges; the timeouts at 11-15 s are I/O-bound Blob/cache reads, not CPU.

---

## F. Query analysis: the top 20 and why they are expensive

### F.1 What the primary index actually does for a mint-keyed read (EXPLAIN indexes=1, live)

```
-- old mint (EgoV…), unbounded
ReadFromMergeTree (pulse.trades)
  MinMax     Condition: true   Parts 1666/1666  Granules 223647/223647
  Partition  Condition: true   Parts 1666/1666  Granules 223647/223647
  PrimaryKey Condition: true   Parts 1666/1666  Granules 223647/223647   <- the sort key is useless for mint
  Skip idx_mint bloom_filter GRANULARITY 4       Parts 222/1666  Granules 1954/223647   (~16 M rows)

-- 1-day-old mint (H8WT…, 197k trades) with slot >= create_slot
  PrimaryKey Keys: slot  Condition: (slot in [451796516, +Inf))  Parts 11/1666  Granules 1254/223650  (~10 M rows)
  Skip idx_mint                                               Parts 11/11    Granules 1254/1254     (bloom skips NOTHING inside the day)

-- same old mint on transfers (ORDER BY mint, slot, …)
  PrimaryKey Keys: mint  Condition: (mint in [...])  Parts 1507/2034  Granules 1507/48541   (one granule per part = 12 M rows, because there are 2,034 parts)
```

Three facts follow: (1) on the current key every single-mint read costs "granules where the bloom cannot exclude the mint", i.e. 1-2 M rows minimum and 16 M+ for old mints; (2) the `slot >=` bound only shrinks the candidate set to the mint's lifetime, which for a hot mint is the entire day (10 M rows); (3) with a mint-first key the floor becomes "one granule per part that contains the mint", so **part count on the cold tier is the new limiting factor** and must be driven to 1 part per partition.

Marks: 112,560 (hot) + 112,729 (blob) primary-key marks on trades = 8192 rows per mark; bloom marks 213k (`idx_mint`, 56 MiB) + 200k (`idx_trader`, 470 MiB). `MarkCacheBytes` is pinned at its 2 GiB cap with 7.07 M files, 99.5 % hit; raising it buys nothing.

### F.2 Classification

| Class | Definition | 24 h share |
|---|---|---|
| fast | < 50 ms, < 100 k rows | ~1.2 M calls (point lookups, rollup reads, chart reads) but still 3.6 TiB because of the parts x granularity floor |
| acceptable | 50 ms-1 s, bounded, < 5 M rows | wallet PnL, buyers union, tape pages: ~40 k calls, ~4 TiB |
| slow | 1-15 s, 5-50 M rows | raw counters / exec-fee / min-max-slot / ATH on old mints: ~35 k calls, **~38 TiB** |
| dangerous | hits a limit or a deadline; reads Blob | 2,915 killed/day reading 14.2 TiB; 495 classify scans at 29 s avg; 6,843 Code-164 rejections of one shape; 7 `trader_pnl_daily` scans at p99 133 s |

### F.3 Family-by-family verdicts

| # | Family | Why expensive | Redesign |
|---|---|---|---|
| 1-2 | raw counters scan (`rebuild_counters`, 22.4 k calls, 24.4 TiB, 2,600 timeouts) | slot-sorted table; bound = mint lifetime; old mints span 60+ partitions incl. Blob; runs at 11-15 s deadlines | Mint-first table (§L) makes it read only the mint's own rows (ft-1: 3.16 M → 0.13 M rows, p95 12.6 s → 0.44 s). Then the rollup (`mint_daily`) must be authoritative for old mints so this shape only runs for the current day; it is served today because the fee model gate forces raw for fees (`fee_model_current=0`, cutover 08-07 < 08-14). Fix the fee gate (§S phase 1) and the family drops to today's partition only. |
| 3, 5 | exec-fee sum (27 k calls, 9.8 TiB) | same; 19.8 k are already slot-bounded (1.8 M rows/call) — the bound floor | Add `exec_fee_lamports`-class sums to `mint_daily` (it already has `fees_lamports`; the executed-fee formula needs `network_fee`, `counted_tip`, `router_fee_gross` sums per (mint, day)). Then this is a rollup point read. |
| 4, 19 | per-mint classification `GROUP BY mint` over a day/slot window (809 calls, 5.8 TiB, 17-39 s) | reads whole partitions at 1 thread (background lane `max_threads=1`) and computes price from reserves at read time | Precompute per-(mint, day) priced-trade counts in `mint_daily` (add `priced_trades`, `buys_priced`, `sells_priced` states using the same `ohlc_eligible` predicate the candle MV uses); the classifier becomes a `mint_daily` scan. |
| 6, 8 | `min(slot), max(slot), count()` / `min(slot)` per mint (7.2 k calls, 5.7 TiB) | unbounded lifetime scans | Serve from `mint_daily` (`min(min_slot)`, `max(max_slot)`, `sum(trades)` already exist: family 13 does exactly this at 158 k rows/call). The raw variant exists for the gate-closed / unanchored path; after the fee-gate repair it should only run for mints with no rollup rows (< 1 day old). |
| 7 | trade tape page (431 calls, 2.25 TiB, 36 M rows/call) | `WHERE mint=? ORDER BY block_time DESC LIMIT n` on a slot-sorted table reads every granule the bloom admits | Mint-first key with `slot` second gives `optimize_read_in_order` and reads ~one granule per page. |
| 9 | `creates FINAL` slot-window paging (6.8 k calls, 1.8 TiB) | `FINAL` on a 4.2 M-row RMT with 14 parts; the window predicate is on `block_time` but the key is `mint` | Replace `FINAL` with `LIMIT 1 BY mint` (measured 43 → 7 ms on wallet_links) and use the projection `p_by_creator`-style secondary ordering: a projection `ORDER BY (slot, mint)` on `creates` (4.2 M rows, ~250 MiB) makes the window read O(page). |
| 10 | buyers union (19 k calls, 1.56 TiB) | two bounded scans (trades + trades_unpriced) per call | Mint-first key; `trades_unpriced` already mint-keyed (reason first — put `mint` first, `reason` second, since every read filters mint) |
| 11 | ATH `maxIf(price)` raw (2 k calls, 1 TiB, 48 limit kills) | fallback when `mint_price_summary` says uncovered (84/h) | Coverage is the problem: the summary backfill stamp was never run on prod; run it (§S phase 1) and the raw path stays only for < 1 h-old mints. |
| 12 | wallet PnL per trader (2.5 k calls, 1.4 TiB) | `trader` is not in any sort key; `idx_trader` bloom (470 MiB) admits ~4.5 M rows per call | `trader_pnl_daily` already exists `(mint, trader, day)` but is keyed mint-first; a **projection `ORDER BY (trader, day, mint)`** on `trader_pnl_daily` (10 GiB → ~+10 GiB, acceptable) or a second MV target keyed trader-first turns the 90-day wallet page into a range read. Drop `idx_trader` from trades afterwards (-470 MiB of marks, -1 bloom per insert). |
| 13 | `mint_daily` point reads (122 k calls, 0.97 TiB, 158 k rows/call) | 46 parts x 8192 rows x 19 monthly partitions | `mint_daily` should be ~5 parts: set `min_age_to_force_merge_seconds=600` + `min_age_to_force_merge_on_partition_only=1` and `index_granularity=1024` (6.6 M rows → 6.4 k marks); expected 158 k → < 10 k rows/call. |
| 14, 17, 18 | `coverage`, `creates`, `holder_book_meta`, `graduations`, `holder_snapshots`, `cohorts`, `wallet_links`, `mint_price_summary` point reads (~900 k calls/day, ~2.4 TiB) | 8-14 parts each x 8192 rows per granule; each call reads parts x 8192 rows to return 0-1 row | Same two knobs (`index_granularity` 512-1024 on tables < 5 M rows; forced merge to ≤ 3 parts) cut the floor 8-16x. The 220 k/day `coverage` and 124 k/day `creates` lookups are indexer-internal state reads that belong in Redis (they are keyed by mint and updated by the same process); ClickHouse should be the durable copy, not the hot path. |
| 15 | `count() FROM trades WHERE mint IN (...) AND day = ?` (494 calls, 0.5 TiB) | IN-list over a day partition on a slot-sorted key | Mint-first key: partition + key range per mint. |
| 16 | `token_card` cursor paging `mint > ? LIMIT n` (9.4 k calls, 0.47 TiB) | `(chain, mint)` key is right; 12 parts | fine after forced merge; consider `LowCardinality(chain)` already. |
| 20 | `holder_state` owners per mint (2.8 k calls, 0.26 TiB) | `argMax(..., ver) GROUP BY mint, owner` over an RMT with 22 % duplicates and 36 % zero balances | Partition by `cityHash64(mint) % 64` (or `intDiv(create_slot, 10M)`) so a mint touches one partition; `TTL` zero-balance rows after 7 d (`TTL ingest_time + 7 d DELETE WHERE balance_raw = 0`); schedule `OPTIMIZE ... FINAL` per partition nightly. Or move holder state to a `ReplacingMergeTree` keyed `(mint, owner)` with `is_deleted` (24.8 supports `ReplacingMergeTree(ver, is_deleted)`). |
| — | `SELECT mint FROM mint_daily WHERE mint IN [...] GROUP BY mint HAVING sum(trades) >= ?` (6,843 rejections/day, Code 164) | statement > 8 KiB is POSTed by clickhouse-rs with `readonly=1`, in-SQL `SETTINGS` then fails | Already-known class (guard-as-URL-options fix pattern from #2498/#2507); this caller was missed. Whatever feature it backs (a search/screen over a mint list) has been failing 100 % on prod. |
| — | `txs_undecodable` ALTER UPDATE claims (5,990/day) | mutation as a lock | Replace with an insert-only claim ledger (`ReplacingMergeTree(claimed_at)` keyed `(venue, window_start)`, read with `LIMIT 1 BY`) or Redis `SET NX`. |
| — | candles repair `DELETE ... WHERE mint IN` (164/day) | lightweight delete = mutation across all parts of the day | Versioned candles (§K): write a superseding row with a higher `version` and let `argMax` pick it; or rebuild the (mint, day) slice into a scratch table and `REPLACE PARTITION` only when a whole day is wrong. |
| — | candles_1m re-seed (308 DROP PARTITION + INSERT SELECT/day, 3.46 G rows from Blob) | reading raw trades for a year of days from Blob to re-derive 1m candles | Derive 1m from `candles_1s` (30 d retained) for the live window and keep a `candles_1m` history that is only ever re-seeded from itself (formula changes should version the MV, not rebuild the table from raw); never read Blob for candles. |

### F.4 Scan amplification table (24 h)

| Family | read_rows / result_rows | read_bytes / result_bytes (est.) |
|---|---|---|
| raw counters | 10.0 M : 1 | ~1.1 GiB per result row |
| min/max slot | 16.5 M : 1 | |
| exec-fee | 1.8-17 M : 1 | |
| ATH raw | 10.2 M : 1 | |
| coverage point read | 256 k : 1 | 2.8 MiB per result row |
| creates point read | 807 k : 1 | 3.4 MiB per result row |
| mint_daily point read | 158 k : 1 | |
| chart read (candles_1m, 50 rows) | 400 : 1 | 2.2 MiB per call (fine) |
| whole workload | **4,794 : 1** | 49.1 TiB : ~15 GiB |

---

## G. ClickHouse feature audit

| Feature | Used today | Verdict |
|---|---|---|
| MergeTree family | RMT for facts, AMT for rollups, plain MergeTree for logs | Correct family choices; `ReplacingMergeTree(block_time)` on trades uses a version column that is identical for duplicates (so "last wins" is arbitrary, fine for exact duplicates but wrong for re-decoded rows: the 171 (signature,event_index) keys/day that map to two mints). Use `ReplacingMergeTree(ingest_version)` with a monotonic writer version. |
| Partitioning | day on trades/transfers/candles/slot_expected; month on rollups; none on state tables | Day is right for the 60-day hot window (TTL drops/moves by part) and wrong for Blob (451/859 partitions, dust). Target: day for hot, **month for cold** (re-partition on move via a second table, §O), `tuple()` for state tables, hash-of-mint for holder_state. |
| ORDER BY | trades `(slot, signature, event_index)`; everything else mint-first | Trades is the single largest defect in the system (§F.1). `signature` as the second key column costs 143 GiB for zero read benefit (no reader filters by signature without a mint). |
| Primary index | 8192 everywhere | Right for trades/transfers/candles; wrong for the 2-5 M-row point-lookup tables (256-1024). |
| Data-skipping indexes | `idx_mint` bloom g4 (56 MiB), `idx_trader` bloom g4 (470 MiB) on trades; symbol/name bloom+ngram on creates/token_card | `idx_mint` becomes redundant after the re-sort (drop it, as 0092 does). `idx_trader` is the only thing making wallet queries possible today; replace with a trader-first projection on `trader_pnl_daily` and drop. `ngrambf_v1` on `lower(name)` for search is appropriate; measure its selectivity before touching. |
| Projections | only `creates.p_by_creator` (247 MiB); 0036 trades projection never applied | Projections are the right tool for exactly two cases here: `trader_pnl_daily` trader-first and `creates` slot-window paging. Do NOT put a projection on `trades` (doubles 283 GiB and doubles merge cost; the re-sort is the fix). |
| Materialized views | 5 live MVs off trades + 2 backfill MVs off Null tables | Correct pattern (Null-table backfill is the canonical way to re-fold). Missing: `deduplicate_blocks_in_dependent_materialized_views=1` and insert tokens so replayed blocks do not double-fold; a 1s→1m→coarser chain instead of two independent MVs off raw trades. |
| AggregatingMergeTree | candles, mint_daily, trader_pnl_daily, mint_price_summary | Right engine. `argMin/argMax` states for open/close with `(slot, tx_index/event_index)` ordinal is the correct deterministic OHLC. |
| SummingMergeTree | not used | Not needed; AMT with `SimpleAggregateFunction(sum)` already gives it. |
| ReplacingMergeTree | 30+ tables | Used correctly for state tables; misused as "unique constraint" on trades where merges are the only dedup and the MV fan-out happens before the merge. |
| TTL | move-to-cold on trades/transfers; delete on candles/pnl/unpriced; none on 7 growing tables | Add `holder_state` zero-balance TTL and a 180-365 d delete on `mint_daily`, `trader` history; `transfers` 30 → 60 d as intended by 0040. |
| Storage policies / tiering | hot_cold with `prefer_not_to_merge` cold | Keep the policy; add a **pre-move compaction** step (OPTIMIZE FINAL per partition before it crosses the TTL) so Blob only ever receives 1-2 parts per partition. |
| Replication / sharding / Distributed | none | Not needed for throughput (ingest is 225 rows/s). Needed for availability only; see §H/§I for when a replica pays for itself. |
| Compression / codecs | ZSTD(1) default; DoubleDelta+ZSTD on block_time; nothing else | Add per-column codecs (§C.4); expected -35 to -45 % on trades with the re-sort (ft-1 measured -38.5 % from ordering alone). |
| Object storage | Azure Blob Hot via `blob_cached` (45 Gi cache) | Right tier (op-dominated cost is now ~$22/mo). The problem is dust and query shape, not the tier. |
| Lightweight DELETE / mutations | 164 deletes + 5,990 updates per day | Wrong tool for a queue and for per-mint repair; see §K/§N. |
| async_insert | off | Not needed: the app batches; keep off (it would hide the fan-out cost, not remove it). |
| Query cache | off | Not useful for per-mint point reads with ~0 repeat within 1 s. |
| `cancel_http_readonly_queries_on_client_close` | 0 | Turn on in the `<default>` profile (it is on ft-1 since #2460). |
| Settings profiles | `st_interactive` / `st_background` defined, **nothing bound to them** (user `trenchers` = `<default>` profile, per-query SETTINGS instead) | Bind two users; that also closes the "`=0` bypass" (no `<min>` constraints) noted in the docs. |
| system logs | query_log 7 d (6.9 GiB), processors_profile_log 150 M rows (2.8 GiB), trace_log | Disable `processors_profile_log` (nothing reads it); keep query_log 14 d (the ops rollup already condenses it). |

---

## H. Architecture options

All three options keep the same logical data model (§I) and the same ingestion contract (§M). They differ in how much is physically rebuilt and how availability is provided. Numbers are for today's load (18-20 M trades/day, 49 TiB/day reads) and the 10x case (200 M trades/day).

### Architecture A: minimal change (same node, same tables, fix the shape)

```
 indexer ──5-10 s batches──▶ clickhouse-0 (E4ps_v6, P20 512 GiB)
                               trades (mint-first, day partitions, codecs)  ── TTL 60 d ──▶ Blob (compacted, 1 part/partition)
                               candles_1s (MV) ─▶ candles_1m (MV off 1s)
                               mint_daily / trader_pnl_daily / mint_price_summary (MVs, dedup tokens)
                               state tables (granularity 512-1024, forced merge)
```

| Aspect | A |
|---|---|
| Tables | same names; `trades` re-sorted via copy + `EXCHANGE` (0092); `trades_recent` (0093) only if the slot-window readers still need it after `optimize_read_in_order` on `(mint, slot)` is measured |
| Partition | trades day (hot) + day (cold, compacted to 1 part); no repartition on move |
| ORDER BY | `(mint, slot, sig_hash, event_index)`; `signature` FixedString(64) out of the key |
| Storage policy | unchanged `hot_cold`, 45 Gi cache; pre-move `OPTIMIZE FINAL` job |
| Replication / sharding | none; RPO from nightly `clickhouse-backup` to Blob + disk snapshot |
| Ingestion | batch ≥ 5 s or ≥ 5,000 rows; `insert_deduplication_token`; MV dedup on |
| Candles | 1s MV from trades; 1m MV from 1s; coarser at read from 1m (as today) |
| Retention | trades 60 d hot → Blob 12 months → delete; candles_1s 30 d; 1m 365 d; holder_state zero-balance 7 d |
| Observability | §P |
| Cost | ~$377/mo → ~$390/mo (backup storage) |
| Failure modes | node loss = outage until PVC re-attaches (~5-10 min) or restore (hours); disk full = deadlock (§E.7); Blob outage = cold reads fail, hot unaffected |
| Migration complexity | low-medium: one 6-8 h online copy + 2 min cutover, everything else flags/ALTERs |
| Fits when | single region, < 3x today's ingest, availability target "minutes of downtime per month acceptable" |

### Architecture B: recommended production architecture (one writer, one replica, tiered by design)

```
 indexer ──▶ clickhouse-0 (writer, E8ps_v6 or E4ps_v6 + P30) ⇄ Keeper (3 small pods) ⇄ clickhouse-1 (replica, reads)
                 trades_hot  (Replicated RMT, mint-first, day partitions, 60 d, local SSD)
                 trades_cold (Replicated RMT, mint-first, MONTH partitions, Blob-only policy, 1 part/partition; fed by a nightly INSERT SELECT of the day that crossed 60 d, then DROP PARTITION on hot)
                 trades_all = Merge(pulse, '^trades_(hot|cold)$')            <- readers use this
                 candles_1s (30 d) ─MV─▶ candles_1m (365 d) ─MV─▶ candles_5m/15m/1h (365 d) ; 4h/1d at read
                 mint_daily (+priced/exec-fee states), trader_pnl_daily (+ trader-first projection), mint_price_summary
                 state tables: token_card/creates/coverage/... granularity 512, forced merge ≤ 3 parts
 st-api reads: replica first (load_balancing=first_or_random), writer if replica lags > 30 s
```

| Aspect | B |
|---|---|
| Tables | hot/cold split for trades (and transfers); `Merge` engine view for readers; rollups gain the columns that eliminate raw scans; candle chain |
| Partition | hot: day; cold: month (12x fewer partitions, 1-2 parts each) |
| ORDER BY | `(mint, slot, sig_hash, event_index)` on both; cold table may use `index_granularity` 16384 |
| Storage policy | hot: local only; cold: `blob` only (no tiering inside a table, so `prefer_not_to_merge` and TTL-move dust cannot recur) |
| Replication | 2 replicas via ReplicatedMergeTree + 3-node Keeper (Keeper is ~100 MiB RAM each); reads on replica; writer failover = promote replica (same tables) |
| Sharding | none |
| Ingestion | as A, plus `insert_quorum=auto`? no: keep `insert_quorum=0` (async replication) and let the replica lag; the indexer writes to one node |
| Candles | 1s → 1m → 5m/15m/1h MV chain; 4h/1d at read from 1h; open candle in Redis from the WS fan-out |
| Retention | hot 60 d; cold 13 months then `DROP PARTITION` (monthly); candles 30 d / 13 mo; rollups 13 mo; holder_state zero-balance TTL |
| Observability | §P plus replication lag, Keeper health |
| Cost | ~$377 → ~$620-680/mo (second E4ps_v6 ~$176, second P20 ~$81, Keeper on existing pool, backups ~$10) |
| Failure modes | node loss: reads continue on replica, writes resume when the writer pod reschedules (PVC) or after promoting the replica (manual, ~15 min); disk full: replica unaffected; Keeper loss: writes become read-only (inserts fail) until Keeper quorum returns — Keeper on 3 different nodes |
| Migration complexity | medium: A first, then convert tables to Replicated in place (`ATTACH` trick or `INSERT SELECT` per partition), add Keeper, add replica; ~2 weeks of work, no user-visible cutover beyond A's |
| Fits when | product needs read availability during node/disk incidents; up to ~5x today's ingest on E8ps_v6 |

### Architecture C: large-scale, multi-chain (sharded by chain, replicated, object-storage-first)

```
 indexer(chain=solana) ──▶ shard S1 (2 replicas)   ┐
 indexer(chain=evm-1)   ──▶ shard S2 (2 replicas)   ├─ Keeper (3) ─ Distributed tables over `cluster_by_chain`
 indexer(chain=evm-2)   ──▶ shard S3 (2 replicas)   ┘
   each shard: trades_hot (local NVMe, 30-60 d) + trades_cold (S3/Blob, zero-copy replication, month partitions)
   candles/rollups per shard (MV chains), global leaderboards via Distributed + `distributed_group_by_no_merge`
   backfill/repair: per-chain staging DB + partition swap; ClickHouse Keeper on dedicated pool
```

| Aspect | C |
|---|---|
| Tables | same per shard, `chain` is the shard key and the first partition component; readers use Distributed tables with `sharding_key = chain` so a chain-scoped query hits one shard |
| Partition | `(chain, toYYYYMMDD)` hot; `(chain, toYYYYMM)` cold |
| ORDER BY | `(mint, slot, sig_hash, event_index)` within a shard (chain is implicit) |
| Storage | NVMe-backed VMs (L-series or E-series with Premium SSD v2) + Blob with `zero_copy_replication` for cold |
| Replication | 2 per shard; Keeper 3 |
| Sharding | by chain (never by mint hash: single-mint reads must stay on one shard) |
| Ingestion | one writer per chain; same batching contract; cross-chain tables (wallet identity) written by one designated shard |
| Candles | same chain per shard; a `Distributed` read for cross-chain screens |
| Retention | as B |
| Cost | 3 shards x 2 replicas x (E8ps_v6 $350 + P30 $150) ≈ $3,000/mo + Keeper + Blob |
| Failure modes | shard loss = one chain degraded; Keeper quorum loss = cluster read-only; Distributed queries are only as fast as the slowest shard (cross-chain leaderboards need pre-aggregation) |
| Migration complexity | high: B first, then re-create tables as sharded, then migrate chains one at a time |
| Fits when | > 5 chains or > 100 M trades/day; a second chain with EVM-scale volume (10-50x Solana pump volume per chain is not expected; EVM DEX trades are ~1-5 M/day per chain) |

**Which assumptions make each one right:** A is right if the team can tolerate ~10 min of read/write unavailability on a node loss and a restore-from-backup for disk loss, which is today's (undocumented) posture, and if ingest stays under ~60 M trades/day. B is right once ClickHouse outages are product outages (bots, terminal counters) or once the read workload needs the second machine, which at 4 vCPU it will within 6-12 months at current growth (§Q). C is right only when a second chain arrives with its own indexer; nothing in C helps Solana-only scale before B's ceiling.

---

## I. Target architecture (B, with A as its first milestone)

```
                                   SOLANA
                                     │  gRPC (LaserStream, Processed) + finalized replay
                                     ▼
                              st-indexerd (single writer per chain)
                    decoder ─▶ validator ─▶ canonical trade event (sig_hash, event_index, mint, slot, tx_index, …)
                                     │
             ┌───────────────────────┼───────────────────────────────────────────────┐
             │ raw/quarantine        │ canonical                                     │ quality
             ▼                       ▼                                               ▼
   trades_unpriced (30 d)     trades_hot  (RMT(ingest_version), mint-first, day)      ingest_breaks / slot ledger / repair ledgers
   txs_undecodable            │   MV: candles_1s ─▶ candles_1m ─▶ 5m/15m/1h            phantom judgments (forked slots)
   programs_undecoded         │   MV: mint_daily (+priced, +exec-fee)                  dedup outcome counters
                              │   MV: trader_pnl_daily (+ trader-first projection)
                              │   MV: mint_price_summary
                              │
                              │  nightly: day crosses 60 d ─▶ INSERT SELECT into trades_cold (month, Blob, 1 part) ─▶ DROP PARTITION hot
                              ▼
                        trades_cold (RMT, mint-first, month partitions, Blob-only)
                              │
                        trades = Merge(hot, cold)   ◀── every reader (api, indexer, ops)
                              │
                     ┌────────┴────────┐
                     ▼                 ▼
               AGGREGATES          CANDLES (open candle from Redis/WS; closed from CH)
                     │
                     ▼
              DATA QUALITY ─▶ REPAIR / BACKFILL: staging DB `pulse_repair`, partition-level rebuild, REPLACE PARTITION, never DELETE/UPDATE on serving tables
```

Placement rules:

1. **One canonical row per (mint, slot, sig_hash, event_index)** in `trades_hot`/`trades_cold`; version = writer's monotonic `ingest_version` so re-decodes (the 171 two-mint keys/day) are resolved by "latest decode wins", not by `block_time` ties.
2. **Readers never touch raw trades for anything a rollup can answer.** After the rollup schema additions in §J, the only raw readers are: the tape (bounded page), buyers/first-N-trades (bounded by slot window), the current-day counters when the rollup is < 60 s stale, and repair.
3. **No mutations on serving tables.** Repairs produce new versions (RMT/AMT rows) or new partitions (`REPLACE PARTITION FROM pulse_repair.<table>`).
4. **Cold data is immutable and compact.** A partition reaches Blob once, as 1-2 parts, sorted mint-first, and is only ever dropped.
5. **Small state tables are read-optimized** (`index_granularity` 512, ≤ 3 parts) or served from Redis with ClickHouse as the durable log.
6. **Every query carries a lane** (`st_interactive` / `st_background` users), a deadline, and `log_comment` with the shape id, and `cancel_http_readonly_queries_on_client_close=1` is on.

---

## J. Table-by-table target design

Types: `FixedString(32)` for base58-32-byte keys (mint, trader, creator, pool, owner, wallet) and `FixedString(64)` for signatures. If the application layer cannot switch encoding in one step, keep `String` and add the codec; the key order is the important part, the encoding is a 27 % storage saving on the two biggest columns. `sig_hash = cityHash64(signature)` is a materialized UInt64.

### J.1 `trades_hot`
```
Table: pulse.trades_hot        Purpose: canonical trades, last 60 days, every interactive read
Engine: ReplacingMergeTree(ingest_version)          (Replicated… in B)
Partition By: toYYYYMMDD(block_time)
Order By: (mint, slot, sig_hash, event_index)       Primary key: (mint, slot)   (PRIMARY KEY prefix shorter than ORDER BY: -50 % pk memory)
TTL: toDateTime(block_time) + INTERVAL 60 DAY DELETE (after the nightly copy to cold has verified counts; the copy job owns the DROP)
Codec: block_time DoubleDelta+ZSTD(1); slot Delta+ZSTD; sig_hash ZSTD; signature FixedString(64) ZSTD(1); trader/mint/creator/pool FixedString(32) ZSTD(1);
       *_lamports / *_reserves / token_amount_raw T64+ZSTD(1); Float64 prices Gorilla+ZSTD; ingest_time DoubleDelta; LowCardinality dims default
Indexes: none (drop idx_mint and idx_trader)
Projections: none
Materialized Views: candles_1s_mv, mint_daily_mv, trader_pnl_daily_mv, mint_price_summary_mv (candles_1m_mv moves to candles_1s as source)
Settings: index_granularity 8192, non_replicated_deduplication_window 1000, ttl_only_drop_parts 1, min_age_to_force_merge_seconds 3600 (collapses a day to few parts once it stops being written)
Expected rows/day: 18-22 M today; 200 M at 10x       Storage/day: ~2.0 GiB at ~110 B/row (ft-1 measured -38.5 % from ordering; codecs estimated another -10 %)
Retention: 60 d hot = ~120 GiB                        Hot/Warm/Cold: hot
Query patterns: WHERE mint = ? [AND slot BETWEEN]; tape ORDER BY slot DESC LIMIT; day counters for the live day; buyers/first trades; repair reads
```

### J.2 `trades_cold`
```
Table: pulse.trades_cold       Purpose: trades older than 60 days, history walks, backfills, analytics
Engine: ReplacingMergeTree(ingest_version)
Partition By: toYYYYMM(block_time)
Order By: (mint, slot, sig_hash, event_index)       Primary key: (mint, slot)
TTL: toDateTime(block_time) + INTERVAL 13 MONTH DELETE
Codec: as hot; consider index_granularity 16384 (halves marks; single-mint reads still granule-bounded)
Storage policy: blob_only (disk blob_cached); parts arrive as 1 per month partition via INSERT SELECT ... ORDER BY key with max_insert_threads 1 and a following OPTIMIZE PARTITION FINAL on hot before MOVE PARTITION TO VOLUME (or write directly with storage_policy blob_only)
Indexes/Projections/MVs: none (rollups already folded when the rows were hot; the cold copy must not re-trigger MVs: insert with `materialized_views_ignore_errors`? no: use a plain table with NO MVs attached — MVs are attached to trades_hot only)
Expected rows: ~1.2 B today (60 d..13 mo), ~6.6 B at 12 mo of 10x   Storage: ~110 B/row → ~130 GiB today
Retention: 13 months, DROP PARTITION monthly            Hot/Warm/Cold: cold
Query patterns: history walk per mint, cohort/birth probes for old mints, analytics; every read bounded by mint and month
```
`pulse.trades` becomes `ENGINE = Merge('pulse', '^trades_(hot|cold)$')` so no reader changes SQL; `trades_hot` keeps the MVs.

### J.3 `transfers_hot` / `transfers_cold`
Same split and key `(mint, slot, sig_hash, event_index)`; hot 60 d (0040's intent), cold 13 months. Fix the writer first (§M): 6.4 M rows/day today vs 8-17 M in August means the source is still partially dead.

### J.4 `candles_1s`
```
Engine: AggregatingMergeTree   Partition: toYYYYMMDD(ts)   Order By: (mint, ts)   TTL: ts + 30 DAY
Columns: open argMin(Float64, (slot, tx_index, event_index)), high max, low min, close argMax(...), vol_sol sum, vol_token sum, trades sum, buys sum, sells sum, version max(UInt64)
MV source: trades_hot (ohlc_eligible predicate as today, main-pool rule 0126/0127)
Rows/day: 6-8 M   Storage/day: ~450 MiB   Reads: 1s/5s/15s/30s charts for the last 24 h only (cap 30 d)
```

### J.5 `candles_1m`, `candles_5m`, `candles_15m`, `candles_1h`
```
candles_1m:  AMT, PARTITION BY toYYYYMM(ts), ORDER BY (mint, ts), TTL 13 MONTH; MV source = candles_1s (argMinMerge/argMaxMerge re-wrapped as states: -State(argMinMerge(open)) etc.)
candles_5m / candles_15m / candles_1h: same shape, MV source = the next finer rung, partition toYYYYMM, TTL 13 MONTH
4h / 1d: computed at read from candles_1h with GROUP BY toStartOfInterval (≤ 6 rows per 1d bucket, cheap)
Rows/day: 1m 0.9 M (55-82 MiB), 5m ~0.4 M, 15m ~0.2 M, 1h ~0.08 M     Parts: monthly partitions => candles_1m goes from 637 parts / 366 partitions to ~15 parts / 13 partitions
```
The chain is a materialized cascade: an insert into `candles_1s` (one part per trades flush) triggers `candles_1m` etc. Because each rung's MV reads only the inserted block, cost per flush is proportional to the block, not to the table. Correctness rule: every rung's `open`/`close` carry the ordinal so `argMin/argMax` across rungs stays deterministic.

### J.6 `mint_daily`
```
Engine: AMT   Partition: toYYYYMM(day)   Order By: (mint, day)   TTL: day + 13 MONTH   index_granularity 1024, min_age_to_force_merge_seconds 600
Add states: exec_fee_lamports sum (the §F family 3/5 formula folded at write), priced_trades/priced_buys/priced_sells sum (family 4/19), last_price argMax, first_priced_slot min, unique_traders uniqCombined64State(trader) (for holder/trader counts without raw)
Rows/day: ~90 k (one per traded mint)   Storage: 1.7 GiB today → ~3 GiB at 13 mo
```

### J.7 `trader_pnl_daily`
```
Engine: AMT   Partition: toYYYYMM(day)   Order By: (mint, trader, day)   TTL 90 d (as today) or 13 mo if wallet history is a product need
Projection: p_by_trader ORDER BY (trader, day, mint) with the same aggregate columns  (+~100 % storage of the table = +10 GiB; replaces idx_trader on trades)
index_granularity 4096
Rows/day: 2.8 M   Storage/day: ~190 MiB (x2 with projection)
```

### J.8 `mint_price_summary`
As today (`AMT ORDER BY mint`), plus `index_granularity 1024` and forced merge; run the one-shot backfill on prod so `uncovered` (84/h) goes to ~0.

### J.9 `holder_state`
```
Engine: ReplacingMergeTree(ver, is_deleted)   Partition: cityHash64(mint) % 32   Order By: (mint, owner)
TTL: ingest_time + INTERVAL 7 DAY DELETE WHERE balance_raw = 0 (ex-holders)      index_granularity 2048
Nightly OPTIMIZE TABLE ... PARTITION <p> FINAL on the 2-3 partitions with the highest duplicate ratio
Rows: 132 M unique today (+6.6 M/day); expect ~130 M after the zero-balance TTL and ~+120 M/month gross, bounded by mint churn
```

### J.10 State / lookup tables (`token_card`, `creates`, `coverage`, `holder_book_meta`, `graduations`, `cohorts`, `holder_snapshots`, `wallet_links`, `pools`, `dex_checked`, `exec_fee_inflated`)
```
Engine: ReplacingMergeTree(ver)   Partition: tuple()   Order By: as today (mint / wallet / (mint, ts))
index_granularity: 512 (creates, token_card, cohorts) or 1024 (others)   min_age_to_force_merge_seconds 300 + min_age_to_force_merge_on_partition_only 0 => steady state ≤ 3 parts
Codec: ZSTD(3) on the text/JSON columns of creates and cohorts
Reads: point lookups become parts x 512 rows ≈ 1.5 k rows/call (today 35-68 k)
Application: the 220 k/day coverage and 124 k/day creates lookups from the indexer move to the in-process/Redis cache it already maintains; ClickHouse stays the durable copy
```

### J.11 Quarantine / quality tables
- `trades_unpriced`: `ORDER BY (mint, reason, slot, sig_hash, event_index)`, day partitions, 30 d (readers filter mint first).
- `txs_undecodable`: split into an append-only fact (`window` rows) and a claim ledger `txs_undecodable_claims` RMT keyed `(venue, window_start)` written by INSERT; the "claim" read is `LIMIT 1 BY (venue, window_start)`. No ALTER UPDATE.
- `ingest_breaks`, `slot_expected`, `shed_ranges`, `candle_repair_queue`, `candle_day_trust`: as today, but `slot_expected` with month partitions (22 day-partitions x 51 parts today for 6 M rows) and `watermark` moved to Redis or written every 30 s (16 k inserts/day for a 5-row table).

### J.12 `ops.*`
Keep the hourly rollups; add `ops.ch_parts_snapshot` (per table/partition/disk: parts, bytes, rows every hour) and `ops.ch_repair_log`.

---

## K. Candle architecture

**Intervals:** the API serves 1s, 5s, 15s, 30s, 1m, 5m, 15m, 1h, 4h, 1d (see §K.5 for what the frontend requests today). Two rungs exist in ClickHouse (1s, 1m); everything else is aggregated at read time from the nearest finer rung.

### K.1 Pipeline

```
trades_hot INSERT (one block per 5-10 s flush)
   └─▶ candles_1s_mv  ──▶ candles_1s (AMT, day partitions, 30 d)
           └─▶ candles_1m_mv (source candles_1s) ──▶ candles_1m (AMT, month, 13 mo)
                   └─▶ candles_5m_mv ──▶ candles_5m ──▶ candles_15m_mv ──▶ candles_15m ──▶ candles_1h_mv ──▶ candles_1h
4h, 1d: SELECT ... FROM candles_1h GROUP BY toStartOfInterval(ts, INTERVAL 4 HOUR)   (≤ 6 input rows per output row)
5s, 15s, 30s: SELECT ... FROM candles_1s GROUP BY toStartOfInterval (≤ 30 input rows per output row; only for the last 30 d)
open candle: served from the indexer's in-memory per-mint window (already exists for WS) via Redis; ClickHouse only serves closed buckets (ts < now() - interval)
```

Why MV chain and not refreshable MVs or a scheduler: the product reads candles within seconds of the trade (bots); a refreshable MV or cron adds a 30-60 s lag and re-reads the day; the incremental MV cost is proportional to the inserted block and is already paid today for 1s and 1m independently. Why not SummingMergeTree: open/close need `argMin/argMax` with an ordinal; AMT is the right engine. Why not a single MV per rung off trades (today's design): each rung re-reads the raw block and re-derives price; the chain reads 1s states (already priced, already main-pool filtered) so rung N+1 costs 1/60th of rung N.

### K.2 Late trades, corrections, duplicates, forks

| Case | Behaviour |
|---|---|
| late trade (heal lane inserts a row for a bucket that already exists) | MV folds an additional state row for (mint, ts); `argMin/argMax` with `(slot, tx_index, event_index)` ordinal makes open/close order-independent; sums are additive → correct as long as the row is NOT a duplicate |
| duplicate delivery of the same block | `insert_deduplication_token = <lane>:<chunk-id>` + `deduplicate_blocks_in_dependent_materialized_views = 1`: the trades insert and every MV target reject the replayed block (both flags required; today only the trades table dedups and only on identical bytes) |
| duplicate row inside a new block (different chunking) | writer's committed-frontier probe (`CH_LIVE_LANE_DEDUP`) + `retain_first_keys` stay; residual 0.16 %/day gets double-folded → repair path below |
| forked-out slot (phantom, ~370 rows/day) | finalized replay marks the slot forked → writer inserts **negative** correction rows? No: AMT states cannot subtract argMin/argMax. Use the versioned-rebuild path: the (mint, day) slice is recomputed from `trades` (with phantoms excluded by `slot NOT IN forked`) into `pulse_repair.candles_1s` and swapped in with `REPLACE PARTITION` per day, or — for single mints — written with a higher `version` column and read with `argMax(state, version)`. The simplest correct design: add `version UInt64` (max) to every candle table; the read side uses `... WHERE version = max` per (mint, ts) is expensive, so instead **repairs rewrite the whole (mint, day) into a new partition-scoped scratch table and REPLACE PARTITION** for days with > N repairs, and for single-mint repairs write the corrected buckets with `trades = 0` deltas? Not possible with AMT. Decision: candle repair = partition-level REPLACE from a rebuild. Frequency today: 9,706 queued phantom repairs, 164 deletes/day. With phantoms excluded at ingest (finalized-replay judgment before the row reaches `trades_hot`, or a 2-slot-behind `Confirmed` stream for candle folding), the repair queue shrinks to real re-decodes (formula changes), which are day-level anyway. |
| formula change (0122/0125/0127 style) | never rebuild from Blob; version the MV, rebuild affected days from `trades_hot` (last 60 d) into `pulse_repair`, REPLACE PARTITION; older candles keep the old formula unless the product needs history rewritten, in which case the rebuild reads `trades_cold` month by month with a `max_execution_time` of hours on the background user, one partition at a time |
| missing candles (no trades in a bucket) | not stored; the API fills gaps client-side or with `WITH FILL` (`SELECT ... ORDER BY ts WITH FILL STEP 60`) |
| partial current bucket | not served from ClickHouse; the indexer publishes the open candle over WS/Redis (it already tracks per-mint windows) |
| backfill of a new mint's history (history walk) | walk inserts go through the same trades insert → MVs fold them; because the walk writes old days it must use `insert_deduplication_token` so a re-walk after restart is a no-op |
| recalculation / repair of a day | `INSERT INTO pulse_repair.candles_1s SELECT <MV query> FROM trades WHERE toYYYYMMDD(block_time)=D` then `ALTER TABLE candles_1s REPLACE PARTITION D FROM pulse_repair.candles_1s`; 1m and coarser rebuilt from the repaired 1s (chain MVs do not fire on REPLACE PARTITION, so the repair job rebuilds each rung explicitly, finest to coarsest) |

### K.3 Expected costs

| Rung | rows/day | bytes/day | parts/day (5 s flush → 10 s) | read cost for a 300-bar chart |
|---|---|---|---|---|
| 1s | 6-8 M | 450 MiB | 17k → 8.6k | 300 rows |
| 1m | 0.9 M | 65 MiB | same (chain) | 300 rows (today 20 k rows/call because of 366 partitions x parts) |
| 5m / 15m / 1h | 0.4 / 0.2 / 0.08 M | 30 / 15 / 6 MiB | same | 300 rows |
| 4h / 1d at read | | | | ≤ 1,800 / 7,200 rows from 1h |

### K.4 What goes away
`candles_1m_mv` off trades; `candles_1m_backfill_null` re-seeds from Blob (3.46 G rows/day); lightweight DELETE repairs; 366 day-partitions on 1m; the 42 k tiny 1m parts/day.

### K.5 Frontend intervals actually requested
From `trenchers_fe` (`src/lib/tradingview/pulse-candles.ts:196-211`, `trenchers-datafeed.ts:2938-2947`, `adaptive-terminal-resolution.ts`, `bot-timeline-hover-candles.ts:26-37`): the terminal chart ladder is `1S 5S 15S 30S 1 3 5 15 30 60 240 360 720 1440` (14 resolutions; `1440` = 1 day), default `1S`, adaptive first paint through `1S → 15S → 1 → 5` until 300 bars exist, history window 1,500 bars, server cap 2,000 buckets per request. Backend `crates/st-indexer/src/terminal/candles.rs:77-118` accepts the same 14. With `TERMINAL_CANDLE_1M_READ=1` (prod) every resolution ≥ 60 s reads `candles_1m`, sub-minute reads `candles_1s`; all roll-ups are `toStartOfInterval` + `-Merge` at read time. Live bars arrive over WS (`live_bars`/`bar_reset` frames, 250 ms coalescer) and the FE currently ignores `live_bars` and folds trades client-side (ingestion audit §4.9/§4.10). Design consequence: the physical rungs that matter are 1s (sub-minute, ≤ 30 d), 1m, 5m, 15m, 1h (the `3`, `30`, `360`, `720` resolutions are cheap read-time roll-ups of 1m/5m/1h: ≤ 12 input rows per bar); 4h and 1d read from 1h.

---

## L. Trade architecture

```
raw event (gRPC Processed)      trades_unpriced (dust / exotic_quote, 30 d)   <- quarantine, mint-first key
      │ decoder + validator          ▲
      ▼                              │ not priceable
canonical trade ──── priced? ────────┘
      │ yes
      ▼
trades_hot (60 d, mint-first) ──nightly copy──▶ trades_cold (13 mo, month partitions, Blob)
      │                                              │
      └────────── Merge('^trades_(hot|cold)$') = pulse.trades (readers) ◀─────┘
      │
      ├─ MV ─▶ candles_1s ─▶ chain
      ├─ MV ─▶ mint_daily (counters, fees, priced counts, exec-fee, uniq traders)
      ├─ MV ─▶ trader_pnl_daily (+ trader-first projection)
      └─ MV ─▶ mint_price_summary
```

Decisions and why:

- **Two physical tables instead of one tiered table.** TTL-move tiering inside one table is what produced 1,365 Blob parts and 451 partitions, and `prefer_not_to_merge` makes them permanent. A copy step (`INSERT INTO trades_cold SELECT * FROM trades_hot WHERE day = D` with `optimize_on_insert`, then verify `count()` equality, then `DROP PARTITION D` on hot) guarantees one part per month partition and lets the cold table have its own partition key and granularity. The `Merge` engine keeps a single read name. Cost of the copy: ~3 GiB/day at night, on the background user.
- **`sig_hash` in the key, `signature` out of it.** No reader filters by signature without a mint; the dedup key `(mint, slot, sig_hash, event_index)` is unique in practice (64-bit hash within a mint+slot: collision probability ~1e-13/day). The 88-byte signature stays as a column for the tape and links, encoded as 64 raw bytes.
- **`ingest_version` as the RMT version.** A monotonic UInt64 (unix ms of the flush or the writer epoch << 32 | seq) so a re-decoded row supersedes the old one deterministically; today `ReplacingMergeTree(block_time)` cannot express "this decode is newer".
- **No `recent_trades` table.** 0093 exists because slot-window readers (restart catch-up, consistency counts, gap-heal probes) got 30-50x slower on the mint-first ft-1 table. Under the target those readers use `slot_expected`/`ingest_breaks` ledgers for coverage and, where they must scan rows, read the hot table with `PREWHERE slot BETWEEN` on a 60-day table whose parts are day-scoped (partition pruning by `block_time` still applies because the readers can bound `block_time` from the slot range: slot→time is monotonic at ~2.5 slots/s). If measured p95 for those five shapes stays > 2 s after the re-sort, add 0093 as a 3-day slot-ordered MV target (its cost is one more MV fan-out).
- **Layers that are NOT introduced:** no separate `raw_trades` table (the raw bytes are not stored anywhere today and nobody has asked for them; if replay from raw is wanted, spool gRPC frames to Blob as files, not into ClickHouse); no `canonical_trades` vs `validated_trades` split (validation happens before the insert; the quarantine tables are the "invalid" bucket); no token-level aggregate beyond `mint_daily` + `mint_price_summary`.

---

### F.5 Code-path notes from the read-path audit (file:line in `solana-terminal` @ 99a7270df; full detail in `architect/evidence/clickhouse-2026-09-30/audit-readpath.md`)

- Counter rebuild raw scan: `crates/st-indexer/src/trade_backfill.rs:4082-4119`; memory is the `LIMIT 1 BY signature, event_index` hash set (no spill path, `:1300-1307`); the fee door never opens because `fee_model_current` is structurally 0 on prod (`mint_daily.rs:3105-3115`, cutover 2026-08-07 < `FEE_MODEL_MIN_CUTOVER` 20260814).
- Post-write shadow verification (`CH_SHADOW_VERIFY_POST_WRITE=1`, `trade_backfill.rs:4650-4675`) re-runs the raw scan for every mint the heal lanes just rebuilt.
- ATH raw arm `trade_backfill.rs:3601-3618`; cohort birth probe unbounded second arm `cohort_backfill.rs:1750-1790` (~33 s per call from Blob).
- Top-traders / holders lifetime refresh runs on the **interactive** lane (priority 1, 4 threads, 8 s) as a background job (`terminal/traders.rs:1079-1140`), 959 reads/day at p50 16.8 M rows; the `trader_pnl_daily` rollup path there is dead code (`traders.rs:262-273` hard-codes `has_token_decimal_provenance=false`).
- Pro-trader classifier (`pro_trader_reconciler.rs:374-400, 706-731`): raw path cannot fit (485 M rows / 59 GiB / 8 GiB spill); rollup path scans the whole 90-day `trader_pnl_daily` because `day` is the third key column (158 s single-thread every 6 h; the 7 calls/day at p99 133 s in §D.3).
- Gate screen: full scan of the no-TTL `mint_daily` every 270 s (`mint_daily.rs:955-978`); single-flight losers return CLOSED → raw fallback bursts.
- Five background lanes scan whole days of `pulse.trades FINAL`: trust verifier every 30 s while unjudged (`candle_trust.rs:971-980`), 1m backfill (`candle_backfill.rs:465-494`), gate fold-confirm (`mint_daily.rs:1052-1066`), PnL backfill (`trader_pnl_backfill.rs:426-441`), fold auto-ledger (`mint_daily_fold.rs:464-470`).
- Creator-keyed reads on `creates` (dev-tokens `dev_tokens.rs:66-99` at 60 s; dev-ratio two full scans + join every 300 s `dev_ratio_reconciler.rs:541-566`) do not use `p_by_creator`.
- st-api reads (`st-api/src/clickhouse_trades.rs:133`, raw reqwest, 150 s timeout, `<default>` profile) carry no `readonly`, no `log_comment`, no `cancel_http_readonly_queries_on_client_close`, no `max_rows_to_read` except one route; wallet ledger W2 reads the whole wallet's `wt.fills` with no slot bound on every card build (`wallet_ledger/ch.rs:485-549`) and W1 polls coverage every 2 s per walking card (`routes/wallet_ledger.rs:239-240`).
- Candles: FE polls `/candles` every 2 s per open chart with a ClickHouse tail read each tick (`http_server.rs:1478-1487`) although the in-RAM `LiveBarBook` already folds the live edge; `/open` re-reads 1,500 bars bypassing the ring; pool/quote charts always read raw trades.
- st-ai market reads (`st-api/src/routes/internal_ai.rs:1606-1638, 1996-2049`) are per-mint 30-day raw trades scans (two per call), same family as the 29 TiB/day read deleted in September.
- No read anywhere sets `log_comment`; `st_interactive`/`st_background` server profiles exist since 08-02 but nothing selects them; `<default>` accepts `max_execution_time=0`.

---

## M. Ingestion architecture

### M.1 Today (from the ingestion audit, `architect/evidence/clickhouse-2026-09-30/audit-ingestion.md`; prod values from `k8s/frankfurt/apps/st-indexerd.yaml`)

```
LaserStream gRPC (Processed commitment, laser.rs:1010) ─▶ decoder ─▶ registry/handlers ─▶ WriterEvent::{Trade, Transfer, Create, …}
        └─▶ mpsc channel (100,000, hard-coded; 23+5 producers use try_send and DROP silently on full)
             └─▶ single writer task (persistence/clickhouse.rs)
                    ├─ TradeBatchState: live lane, flush at CH_WRITER_BATCH_SIZE=5000 rows or CH_WRITER_MAX_BATCH_AGE_MS=5000 (code default 1000; clamp 50..10000)
                    │     pre-flush: retain_first_keys (in-batch dedup) → committed-frontier probe (CH_LIVE_LANE_DEDUP, fails OPEN after 12 s) → INSERT RowBinary, log_comment writer=live lane=<lane> rows=N, no client timeout, retries 3 x 1 s
                    ├─ old-partition lane (rows ≥ 2 days old): split_preexisting probe (fails OPEN after 15 s wall), seal 25k rows / 300 s, 50k-row inserts, 120 s timeout, 10 failures → shed to shed_ranges, then mint_daily fold via the Null-table MV
                    └─ ~20 small-table Inserters (clickhouse-rs Inserter, shared 5 s cadence CH_SMALL_TABLE_MAX_BATCH_AGE_MS): buffer discarded on failed commit, no dedup token, no log_comment
 Dedup: server non_replicated_deduplication_window=1000 (byte-identical blocks only, ~17 min at 5 s); MVs fold every accepted block (deduplicate_blocks_in_dependent_materialized_views=0)
 Forks: first-copy-wins with ~15 min memory; finalized replay (J7 recount) samples ~0.14 % of slots and only RECORDS phantoms; nothing deletes a phantom row
 Restart: resume disabled on prod (ST_RESUME_FROM_SLOT=0); graceful shutdown drops up to 100k accepted events (no drain, no counter)
```

Measured consequences: 0.16 % residual duplicate keys per day in the raw table (collapsed by merges, but already folded into 5 MV targets); ~370 phantom trades/day from skipped slots reaching users, bots and candles; every deploy loses whatever is in the channel; a 4x part-rate regression on 09-26..29 went unnoticed.

### M.2 Target ingestion contract

| Property | Design |
|---|---|
| Batch policy | flush when **either** `rows ≥ 20,000` **or** `age ≥ 5 s` (live lane) / `age ≥ 10 s` (state tables) / `age ≥ 30 s` (ledgers, watermark); enforced by a startup assertion on the env and a Prometheus contract alert (`parts/h per table > 2x expected for 15 min`). At 225 rows/s the live lane flushes every 5 s at ~1,100 rows; at 10x (2,250 rows/s) it flushes every ~9 s at 20k rows. |
| Idempotency | every INSERT carries `insert_deduplication_token = <writer_epoch>:<lane>:<chunk_seq>` where chunk_seq is durable in the lane's cursor (ledger row or Redis) so a retried/replayed chunk is byte-for-byte the same block AND has the same token; server `deduplicate_blocks_in_dependent_materialized_views = 1` so the five MV targets reject the replay too; `non_replicated_deduplication_window` raised to 10,000 on trades (≈ 14 h at 5 s) and set on every MV target. |
| Row identity | `(mint, slot, sig_hash, event_index)` with `ingest_version` (UInt64 = epoch<<32 \| seq) as the RMT version: a re-decode is a new version, merges keep the latest, readers use `LIMIT 1 BY` with `ORDER BY ingest_version DESC` or `FINAL` on bounded ranges. |
| Out-of-order / late rows | accepted into whatever day partition they belong to; the writer tags `lane` and the row's `ingest_version`; rollup MVs fold them (additive states tolerate late arrival); candle correctness relies on the ordinal in argMin/argMax. Rows older than the hot window go straight to `trades_cold` (through a daily staging partition) never to `trades_hot`. |
| Forks | keep Processed for latency; add a **confirmed watermark**: rows are inserted immediately with `fork_status = 0 (unjudged)`; the finalized replay judges every slot (not a 0.14 % sample) within ~2-3 min and for skipped slots writes a `slot_forked` ledger row; the MVs fold from a `trades_confirmed` Null-table stage that the writer feeds only after judgment? That adds 2-3 min of latency to candles/counters, which the product will not accept. Chosen design: fold MVs from Processed (as today), judge every slot, and **repair** the affected (mint, day) cells through the partition-level rebuild (§N) with a target of < 10 min between judgment and repair. The raw phantom row itself is superseded by a tombstone version (`ingest_version` higher, `is_deleted = 1` with `ReplacingMergeTree(ver, is_deleted)`), so readers with `FINAL`/`LIMIT 1 BY` never see it and `trades_cold` never receives it. |
| Backpressure | the channel drop policy becomes: block the live producer for up to 2 s, then spill to a local disk queue (a bounded append-only file per lane, replayed with the same tokens), never drop; the metric `st_indexer_writer_spilled_rows_total` replaces silent `try_send` failures. |
| Deploys | pre-stop hook: stop consuming, flush all lanes, persist cursors, exit; the new pod resumes from the durable cursors (the `ST_RESUME_FROM_SLOT=0` kill switch is retired once the token-based dedup makes replay idempotent). |
| Failure recovery | ClickHouse down → spill queue on local disk (bounded at e.g. 2 GiB ≈ 1 h of trades), alert at 25 %; on recovery replay in order with tokens; if the spill overflows, the gap is recorded in `ingest_breaks` for the gap-heal lane instead of silently losing rows. |
| Backfill / reprocess | never through the live writer: staging DB + partition swap (§N). |
| Client | one `clickhouse` Client per process with a connection pool; every INSERT with `send_timeout`/`receive_timeout` (30 s / 120 s), `http_receive_timeout` aligned server-side; every SELECT through a lane user (`st_interactive` / `st_background`) with `log_comment = <shape_id>` and `cancel_http_readonly_queries_on_client_close=1`. |

### M.3 Expected effect

| Metric | Today | Target |
|---|---|---|
| trades inserts/day | 17.3k (5 s) | 17.3k (5 s) today; grows sub-linearly (rows-bound at 10x) |
| new parts/day (all tables) | ~470k (regressed to 690k on 09-27..29) | < 60k (5-table trades fan-out 17k x 5 = 86k → the candle chain and monthly rollup partitions cut it further; state tables at 10-30 s: ~25k) |
| merge write bytes/day | ~200 GiB | < 40 GiB |
| duplicate folds into MVs | 0.16 % of rows + every replay | ~0 (token + MV dedup) |
| rows lost per deploy | up to 100k | 0 |
| phantom rows visible to readers | ~370/day permanently | 0 after judgment (< 10 min) |

---

## N. Backfill and healing architecture

### N.1 Today
Eleven producers (restart replay, chain catch-up, gap heal small/large, J1 slot audit reingest, history walk, history heal, seven-day backfill, cohort backfill, transfers backfill, quarantine replay, unpriced reprice) all write through the same live writer into the serving tables; the old-partition lane probes for pre-existing keys (fails open), sheds after 10 failures, and the MVs fold whatever gets through. Repair of derived tables is by lightweight `DELETE` (candles), `ALTER UPDATE` (txs_undecodable), `DROP PARTITION` + re-insert (candles_1m re-seed, from Blob), and per-cell rollup repair (`rollup_repair.rs`, 60 cells/h). `ingest_breaks` has 212k open `slot_missing_rows` and 3.8k open `phantom_finalized` rows that nothing consumes except the candle repair queue (9.7k queued, 1.3k failed).

### N.2 Target

```
detect  ─▶  slot ledger (expected vs landed per slot, every slot judged by the finalized replay within minutes)
             ├─ missing slots / rows  ─▶ gap-heal lane (bounded gRPC replay) ─▶ writer with tokens (idempotent)
             ├─ forked slots          ─▶ tombstone versions for the phantom rows + repair cells
             ├─ decode change (formula, main-pool, tx_index) ─▶ REPROCESS job (never the live lane)
             └─ rollup drift (rollup vs raw per (mint, day)) ─▶ repair cells
repair  ─▶  pulse_repair.<table> (same DDL, no MVs, no TTL, `storage_policy=default`)
             1. rebuild the unit (a day partition of trades_hot; a (mint, day) slice of a rollup; a day of candles_1s and its coarser rungs)
             2. verify: count()/sum() parity + a sampled key diff against the serving table
             3. swap: ALTER TABLE <serving> REPLACE PARTITION <p> FROM pulse_repair.<table>   (atomic, no mutation, old parts detached → dropped after 24 h)
             4. for rollup cells: INSERT a superseding state? AMT cannot subtract → repair the whole (mint, day) via a per-mint partitioned scratch and `INSERT ... SELECT` only when the target row is first deleted; because that needs a mutation, rollups are repaired at PARTITION granularity (month) with REPLACE PARTITION from a rebuild that reads trades_hot/trades_cold once per month partition, scheduled nightly for partitions with > N drifted cells; individual cells are patched in Redis/served with raw fallback until then
record  ─▶  ops.ch_repair_log (unit, reason, rows_before/after, duration, who)
```

Rules: repair jobs run as the `st_background` user with `max_threads=1`, `max_execution_time` 1800, `priority 10`; one unit at a time; never during the nightly hot→cold copy; the serving tables are never the target of `DELETE`, `UPDATE`, or `DROP PARTITION` except through the swap. Backfill of a brand-new mint's history (history walk) is the only case that writes old days through the live writer, with tokens, and only into `trades_cold` via a daily staging partition when the day is past the hot window.

Why this is safe for production reads: `REPLACE PARTITION` is a metadata operation; rebuild reads run at 1 thread on the background user; the serving table keeps serving the old partition until the swap.

---

## O. Storage tiering

| Dataset | Hot (local P20/P30) | Cold (Blob, cached) | Delete |
|---|---|---|---|
| trades | 60 d (`trades_hot`, ~120 GiB after re-sort+codecs) | 61 d .. 13 mo (`trades_cold`, month partitions, ~110 B/row, 1 part/partition; today's 1.2 B cold rows ≈ 130 GiB) | > 13 mo `DROP PARTITION` |
| transfers | 60 d | 13 mo | > 13 mo |
| candles_1s | 30 d | none | > 30 d |
| candles_1m/5m/15m/1h | 13 mo (month partitions, ~1.5 GiB/mo total) | none (small) | > 13 mo |
| mint_daily, trader_pnl_daily, mint_price_summary | 13 mo / 90 d (or 13 mo) / forever (2.4 M rows) | none | TTL |
| holder_state | forever for non-zero balances; zero-balance 7 d | none | TTL |
| state tables | forever (all < 2.1 GiB) | none | none |
| trades_unpriced, txs_undecodable, programs_undecoded | 30 d | none | TTL |
| system logs | query_log 14 d, part_log 14 d, text_log 7 d; processors_profile_log off | | |
| backups | nightly `clickhouse-backup` (incremental, to Blob container `ch-backups`, 14 d retention) + weekly disk snapshot | Blob soft-delete 14 d + versioning on `ch-cold` | |

Blob cache: keep 45 GiB but make the cold table the only Blob consumer and set `read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1` for all background readers (already in `st_background`) so backfills do not evict interactive data; `cache_on_write_operations` stays off. Access-pattern basis: 34-38 % of trades partition reads are 61-180 d old today only because raw scans of old mints touch every partition; after the re-sort and rollup coverage the measured old-partition reads are the history walks and cohort probes (~5k/day), which the cache size covers.

Monthly growth under this policy (today's volume, after re-sort/codecs): hot +0 (steady-state 60 d window ≈ 120 GiB), cold +~55 GiB/month (18-20 M rows/day x 110 B x 30 - drops after 13 months), candles +1.5 GiB/month, rollups +0.9 GiB/month, holder_state +~2 GiB/month net.

---

## P. Observability

### P.1 Metrics (Prometheus; source in brackets)

Ingestion: `st_indexer_ch_inserts_total{table,outcome}` [exists], `st_indexer_ch_insert_rows_total{table,lane}`, `st_indexer_ch_insert_duration_seconds{table}` histogram, `st_indexer_ch_flush_reason_total{table,reason=age|rows}`, `st_indexer_writer_channel_fill_ratio`, `st_indexer_writer_spilled_rows_total{lane}`, `st_indexer_writer_dropped_rows_total{producer}` (replaces silent try_send), `st_indexer_ch_dedup_rows_total{lane,outcome}` [exists].
Storage (ClickHouse exporter `:9363`, all exist): `ClickHouseMetrics_PartsActive`, `ClickHouseAsyncMetrics_MaxPartCountForPartition`, `ClickHouseAsyncMetrics_TotalPartsOfMergeTreeTables`, `ClickHouseAsyncMetrics_DiskUsed_default/DiskAvailable_default`, `ClickHouseMetrics_FilesystemCacheSize`; per-table parts/bytes/partitions from `ops.ch_storage_snapshot` (exists) exported by the ops rollup as gauges (new: `ch_table_parts{table,disk}`, `ch_table_bytes{table,disk}`, `ch_partition_parts_max{table,disk}`).
Merges: `ClickHouseMetrics_Merge`, `ClickHouseProfileEvents_MergedRows`, `ClickHouseProfileEvents_MergedUncompressedBytes`, `ClickHouseProfileEvents_Merge`, `ClickHouseMetrics_BackgroundMergesAndMutationsPoolTask`, `ClickHouseMetrics_PartMutation`, new `ch_merge_write_amplification` (recording rule: merged bytes / inserted bytes per table per hour from `ops.ch_parts_hourly`).
Queries: `ClickHouseProfileEvents_Query/SelectQuery/FailedQuery`, `ClickHouseProfileEvents_SelectedBytes/SelectedRows`, `ClickHouseMetrics_Query`, `ClickHouseMetrics_MemoryTracking`; p50/p95/p99 per lane and shape from `ops.ch_query_shapes_hourly` (exists) exported as `ch_query_duration_quantile{lane,shape,q}`; timeouts `ClickHouseErrorMetric_TIMEOUT_EXCEEDED`, `TOO_MANY_BYTES`, `TOO_MANY_ROWS`, `MEMORY_LIMIT_EXCEEDED`, `READONLY`, `CANNOT_PARSE_INPUT_ASSERTION_FAILED` (all exist as `ClickHouseErrorMetric_*`).
Replication (B only): `ClickHouseAsyncMetrics_ReplicasMaxAbsoluteDelay`, `ReplicasMaxQueueSize`, `ClickHouseProfileEvents_ReplicatedPartFailedFetches`, Keeper `zk_*`.
Blob: `ClickHouseProfileEvents_AzureGetObject`, `ReadBufferFromAzureBytes`, `ReadBufferFromAzureRequestsErrors`, `CachedReadBufferReadFromCacheBytes` vs `...FromSourceBytes` (hit ratio), Azure Monitor `Transactions`, `Egress`, `Availability` on `trenchchcold`.
Data quality: `st_indexer_slot_ledger_missing_slots`, `st_indexer_phantom_rows_total{judged,repaired}`, `st_indexer_duplicate_keys_total{lane}`, `st_indexer_mint_daily_gate_open` [exists], `st_indexer_rollup_vs_raw_disagree_total` [exists], `ch_candle_missing_buckets` (recording rule from the trust verifier), `ch_late_rows_total{lane,age_bucket}`, `ch_repair_units_total{table,reason,outcome}`, `ch_unknown_decimals_rows_total`.
Disk (node-exporter, exist): `node_disk_io_time_seconds_total`, `node_disk_read_bytes_total`, `node_disk_reads_completed_total` for the P20 device.

### P.2 Alerts (Prometheus rules; `for` windows chosen to survive the nightly copy/repair windows)

| Alert | Expression (sketch) | Threshold | Severity |
|---|---|---|---|
| ClickHouseDiskUsageHigh | DiskUsed/DiskTotal on `default` | > 70 % for 30 m warn; > 80 % page | page |
| ClickHouseDiskBusy | rate(node_disk_io_time_seconds_total[10m]) | > 0.7 for 30 m | warn |
| ClickHousePartsPerPartitionHigh | `ch_partition_parts_max` | > 150 for 30 m (delay starts at 1000; the shape floor matters at 50) | warn |
| ClickHouseNewPartsRateHigh | sum(rate NewPart)[1h] by table vs 7-day baseline | > 2x baseline for 30 m | warn (this catches the 09-26 regression) |
| ClickHouseMergeBacklog | `BackgroundMergesAndMutationsPoolTask` | > 48 of 64 for 15 m | warn |
| ClickHouseMutationBacklog | `system.mutations` not done (exported) | > 5 for 15 m | warn |
| ClickHouseMergeWriteAmplification | merged bytes / inserted bytes per day | > 20x for 6 h | info |
| ClickHouseInsertLatencyHigh | insert p95 per table | > 500 ms for 10 m | warn |
| ClickHouseInsertFailures | `st_indexer_ch_inserts_total{outcome="failed"}` rate | > 0 for 5 m | page |
| ClickHouseWriterSpilling | `st_indexer_writer_spilled_rows_total` rate | > 0 for 5 m | page |
| ClickHouseWriterDropping | `st_indexer_writer_dropped_rows_total` rate | > 0 | page |
| ClickHouseFlushContract | `st_indexer_ch_flush_reason_total{reason="age"}` per table per hour vs 3600/age_s | > 1.5x for 15 m | warn |
| ClickHouseQueryTimeouts | `ClickHouseErrorMetric_TIMEOUT_EXCEEDED` increase[1h] | > 100/h for 1 h | warn (today 100-150/h; target < 5) |
| ClickHouseQueryP95 | interactive lane p95 | > 250 ms for 15 m | warn |
| ClickHouseQueryP99 | interactive lane p99 | > 2 s for 15 m | page |
| ClickHouseMemoryNearCap | `MemoryTracking` / `max_server_memory_usage` | > 0.9 for 10 m | warn |
| ClickHouseMergeOOM | text_log/error metric MEMORY_LIMIT_EXCEEDED in MergeTreeBackgroundExecutor | > 0 in 1 h | warn |
| ClickHouseReadonlyRejections | `ClickHouseErrorMetric_READONLY` increase[1h] | > 10 | warn (a broken caller) |
| ClickHouseInsertParseErrors | `CANNOT_PARSE_INPUT_ASSERTION_FAILED` increase[1h] | > 0 | warn |
| ClickHouseBlobErrors | Azure `ReadBufferFromAzureRequestsErrors` rate / Azure Monitor NetworkError | > 1 % | warn |
| ClickHouseBlobBytesHigh | ReadBufferFromAzureBytes[1d] | > 1 TiB/day | info (today 2.3 TiB) |
| ClickHouseReplicaLag (B) | `ReplicasMaxAbsoluteDelay` | > 60 s for 5 m | page |
| ClickHouseKeeperDown (B) | `up{job="keeper"}` < 2 | | page |
| ClickHouseBackupStale | time since last successful `clickhouse_backup_last_backup_end` | > 26 h | page |
| ClickHouseMissingSlots | `st_indexer_slot_ledger_missing_slots` | > 0 for 15 m | warn |
| ClickHousePhantomUnrepaired | `phantom_rows_total{repaired="0"}` | > 0 for 30 m | warn |
| ClickHouseDuplicateFolds | `duplicate_keys_total` rate | > 100/h | warn |
| ClickHouseRollupGateShut | `st_indexer_mint_daily_gate_open == 0` | 10 m | page (exists?) |
| ClickHouseCandleMissing | `ch_candle_missing_buckets` | > 0 for 30 m | warn |
| ClickHouseDeadman | `up{job="clickhouse"}` | | page |

### P.3 Dashboards
Extend the existing `clickhouse-workload` Grafana dashboard with: parts/partition heatmap per table+disk, insert cadence per table (flush reason split), merge write amplification, lane p50/p95/p99, timeouts per shape, Blob GETs and bytes with cache hit, disk util and IOPS vs provisioned, repair log, data-quality panel (missing slots, phantoms, duplicates, gate state, candle trust coverage).

---

## Q. Capacity model

Basis (measured): 18-20 M trades/day now (Jun 88 M → Jul 300 M → Aug 560 M → Sep 536 M rows/month), 4.9 GB/day disk growth, 49 TiB/day reads, 4 vCPU at 1.4 avg / 2.3 p95 cores, disk 65 % avg / 87 % p95 busy. Growth assumption: +8 %/month trades (Aug→Sep was flat; Jun→Jul was +240 %) with a 2x step for a new launchpad or chain; the 12-month column also shows 10x for the "what if" case.

### Q.1 Storage (current architecture, no changes)

| | Now | +3 mo | +6 mo | +12 mo |
|---|---|---|---|---|
| trades rows | 1.76 B | 3.3 B | 4.9 B | 8.5 B |
| trades bytes (170-210 B/row) | 283 GiB | 560 GiB | 830 GiB | 1.5 TiB |
| hot disk used (P20 512) | 271 GB | **full at ~+55 d** | | |
| Blob | 176 GiB | 450 GiB | 700 GiB | 1.3 TiB |
| holder_state | 8.7 GiB | 30 GiB | 50 GiB | 95 GiB |
| reads/day (linear in old mints x partitions) | 49 TiB | 75 TiB | 110 TiB | 200 TiB (disk-impossible) |

### Q.2 Storage (target architecture B)

| | Now | +3 mo | +6 mo | +12 mo | +12 mo at 10x |
|---|---|---|---|---|---|
| trades_hot (60 d, ~110 B/row) | 120 GiB | 130 | 145 | 175 GiB | 1.3 TiB (needs P30/P40 or NVMe) |
| trades_cold (13 mo) | 130 GiB | 180 | 260 | 420 GiB | 3.5 TiB |
| candles (1s 30 d + 1m/5m/15m/1h 13 mo) | 18 GiB | 20 | 25 | 35 GiB | 300 GiB |
| rollups (mint_daily, pnl + projection, summary) | 12 GiB | 25 | 40 | 60 GiB | 500 GiB |
| holder_state (zero-balance TTL) | 7 GiB | 12 | 18 | 30 GiB | 250 GiB |
| state + quarantine + logs | 15 GiB | 18 | 20 | 25 GiB | 100 GiB |
| **hot disk (x2 replicas in B)** | ~175 GiB | 210 | 250 | 330 GiB | 2.5 TiB |
| Blob | 130 GiB | 180 | 260 | 420 GiB | 3.5 TiB |
| reads/day | ~5 TiB | 5.5 | 6 | 7 TiB | ~60 TiB |
| CPU (reads + merges) | 1.4 avg → ~0.8 avg | 0.9 | 1.0 | 1.2 cores | ~8 cores (E8ps_v6 x 2 or E16) |
| RAM | 32 GB fine (mark cache 2 → 1 GiB after re-sort) | | | | 64 GB per node |
| IOPS / MB/s needed | < 500 IOPS, < 30 MB/s (from 2,010 / 140) | | | 60 MB/s | 400 MB/s (Premium SSD v2 or NVMe) |
| network | < 5 MB/s | | | | 40 MB/s |

Derivation: rows/day x 110 B (ft-1 measured 19.7 GiB / 202 M rows = 105 B/row on the mint-first table without codecs) x retention; reads = today's interactive 29 TiB/7 d + unlaned 24 TiB/7 d (7.6 TiB/day) reduced by the point-lookup fix (-2.3 TiB) and the raw families moved to rollups (-40 TiB), plus the nightly copy (3 GiB) and repairs.

### Q.3 When the single node runs out

- Disk (P20 512 GiB): with A applied, hot data stabilises at ~175 GiB → no expansion needed for 12 months at +8 %/mo; at 10x, P30 (1 TiB, 5,000 IOPS / 200 MB/s) within 3 months.
- CPU: 4 vCPU carries the target workload at ~1 core; a 3-5x traffic step puts it at ~3 cores → move to E8ps_v6 (8 vCPU / 64 GB) then, not now.
- The second node (B) is an availability decision, not a capacity one, until ~5x.

---

## R. Cost model

| Item | Current (measured 30 d) | A | B | C (3 chains) |
|---|---|---|---|---|
| Compute | E4ps_v6 $176 | $176 | 2 x $176 + Keeper on existing pool ≈ $355 | 6 x E8ps_v6 ≈ $2,100 |
| SSD | P20 $81 + OS P10 $24 | $105 | $210 | 6 x P30 $150 ≈ $900 |
| Object storage | $25 (read ops $22, storage $3) | ~$8 (GETs -90 %) | ~$10 | ~$60 |
| Network | $64 (internet egress $53 — source UNKNOWN, intra-region $11) | $20 (Blob reads -80 %) | $25 | $80 |
| Backups | $7.5 (ad-hoc snapshots) | $15 (nightly incremental to Blob + weekly snapshot) | $20 | $60 |
| Replication | 0 | 0 | included above | included |
| **Total / month** | **≈ $377** | **≈ $325** | **≈ $620** | **≈ $3,200** |

The savings in A come from Blob operations and egress (~$60/mo), not compute; the real return is the 10x read reduction that defers the E8ps_v6 upgrade (+$180/mo) and the P30 (+$70/mo) by at least a year, and removes the 2,800 daily deadline kills that are user-visible. B's extra ~$300/mo buys read availability during node/disk/deploy incidents and a place to run backfills/analytics away from the writer. Nothing here trades latency or reliability for cost: the only cost-motivated choice (Hot-tier Blob, 45 GiB cache) is kept.

---

## S. Migration plan

Every phase has: changes, risk, rollback, expected benefit, validation metric. Phases 1-2 are pure application/config; 3 is the one table rebuild; 4-5 are derived tables; 6 is optional (B); 7 is cleanup.

### Phase 0: audit and gates (this document + 1 week)
- Changes: none in prod. Deploy the observability additions of §P (parts/partition, flush contract, new-part rate, timeouts per shape) so every later phase is measured. Take the "before" benchmark with the ft-1 harness against a prod-shaped workload (`run-benchmark.sh build` from prod `query_log`).
- **Hard gate for everything below: backups.** Deploy the `clickhouse-backup` sidecar (already in `k8s/frankfurt/data/clickhouse.yaml`, never applied), create `ch-backups`, enable Blob soft-delete 14 d + versioning on `ch-cold`, take one full backup and restore it into staging. Until that passes, no DDL on prod.
- Risk: none. Rollback: n/a. Validation: `clickhouse_backup_last_backup_end` < 26 h; restore drill row counts equal.

### Phase 1: low-risk schema/query fixes (1-2 weeks, no table rebuilds)
1. `cancel_http_readonly_queries_on_client_close=1` in `<default>` and both lane profiles; bind two users (`st_interactive`, `st_background`) and point st-api/st-indexer at them; add `<min>1</min>` on `max_execution_time`; every reader sets `log_comment=<shape>`.
2. Fix the Code-164 caller (`mint IN` HAVING screen) with the guard-as-URL-options pattern; fix the `CANNOT_PARSE_INPUT` insert (find via `text_log` with `logger_name LIKE '%HTTPHandler%'`).
3. Fee-gate repair (re-cut `mint_daily_mv` to 2026-08-14 + rebuild 22 days) so counters WITH fees are served from the rollup; run the `mint_price_summary` backfill stamp so ATH `uncovered` → 0. Effect: families 1, 2, 6, 8, 11 (~33 TiB/day) collapse to rollup point reads except for < 1-day-old mints.
4. Move the top-traders/holders lifetime refresh and the pro-trader classifier to the background lane; make the trader-side reads use `trader_pnl_daily` (remove the dead-code guard in `traders.rs:262-273`).
5. Small-table hygiene: `ALTER TABLE ... MODIFY SETTING min_age_to_force_merge_seconds=300` on the state tables and `mint_daily`; `index_granularity` cannot be changed in place → these tables are small enough to rebuild with `CREATE TABLE ... AS` + `INSERT SELECT` + `EXCHANGE` in minutes each (do `coverage`, `creates`, `holder_book_meta`, `graduations`, `mint_daily`, `mint_price_summary`, `token_card`, `cohorts`, `holder_snapshots`, `wallet_links`).
6. Turn off `processors_profile_log`; `query_log` TTL 14 d; drop the 848 + 106 empty `broken-on-start` detached directories (`ALTER TABLE ... DROP DETACHED PART` per name, or the runbook's find/rm after a backup).
7. Stop the candles_1m re-seed loop once seed_version 3 reaches its floor (verify in `candles_1m_backfill_ledger`); never re-seed from Blob again (see Phase 4).
- Risk: low; each item is a flag or a small-table swap. Rollback: flip the flag / `EXCHANGE` back. Expected: reads 49 → ~15 TiB/day, timeouts 2,800 → < 500/day, point-lookup rows/call 35-68k → < 3k, disk busy 65 % → < 40 %. Validation: `ops.v_ch_reads_daily`, `ops.v_ch_top_shapes_daily`, node_disk util, `ClickHouseErrorMetric_TIMEOUT_EXCEEDED`.

### Phase 2: ingestion (1-2 weeks)
- `insert_deduplication_token` per chunk on the trades lanes and the Inserters; `deduplicate_blocks_in_dependent_materialized_views=1`; `non_replicated_deduplication_window=10000` on trades and the 5 MV targets; state tables at 10 s, ledgers/watermark at 30 s; flush-contract metric + alert; pre-stop drain; spill-to-disk queue with a counter (replaces silent drops); INSERT timeouts.
- Risk: medium (writer code). Rollback: `CH_*` kill switches per feature (pattern already used). Expected: new parts 470k → < 120k/day before Phase 4, merge writes -50 %, duplicate folds → 0, 0 rows lost on deploy. Validation: `ops.ch_parts_hourly`, `st_indexer_ch_flush_reason_total`, `st_indexer_writer_spilled_rows_total`, rollup-vs-raw disagree = 0 on a 24 h cohort.

### Phase 3: trades storage redesign (1 day of work, 6-8 h of copy, 2 min cutover)
1. Create `trades_hot_v2` (§J.1 DDL) and `trades_cold` (§J.2), both empty, MVs re-pointed to `trades_hot_v2` only at cutover.
2. Copy cold first: per month partition, `INSERT INTO trades_cold SELECT ... FROM trades WHERE toYYYYMM(block_time)=M` on the background user (`max_threads 2`, `max_insert_threads 1`), verify `count()` and `uniqExact(sig_hash, event_index)` per month, `OPTIMIZE TABLE trades_cold PARTITION M FINAL` while it is still on local disk, then `ALTER TABLE trades_cold MOVE PARTITION M TO VOLUME 'cold'` (policy `blob_only` or hot_cold with immediate move). Disk needed: one month at a time (≤ 90 GiB) — fits in today's 270 GB free.
3. Copy hot: per day partition oldest-first into `trades_hot_v2` (ft-1 pace: 15 M-row partition in ~3 min on 2 vCPU → prod 20 M rows/day x 60 days ≈ 3-4 h on 4 vCPU), `OPTIMIZE PARTITION FINAL` each.
4. Cutover (writer paused ≤ 2 min): copy the delta since the last copied slot; `EXCHANGE TABLES trades AND trades_hot_v2` is not possible across engines with the Merge view, so: `RENAME TABLE trades TO trades_old, trades_hot_v2 TO trades_hot`; `CREATE TABLE trades ENGINE=Merge('pulse','^trades_(hot|cold)$')`; re-attach the 5 MVs `TO` their targets with `FROM trades_hot` (`CREATE MATERIALIZED VIEW ... TO ... AS SELECT ... FROM pulse.trades_hot`, one statement each, prepared in advance); set `CH_TRADES_MINT_ORDERED=1`; resume the writer (it inserts into `trades_hot`).
5. Keep `trades_old` 7 days (raise `max_table_size_to_drop`), then DROP.
- Risk: medium; mitigations: full backup < 24 h old, rehearsal already done on ft-1 (0092 runbook), the Merge view keeps every reader's SQL unchanged, slot-window readers are the known regression (measure the five shapes in the first hour; if p95 > 2 s enable 0093 `trades_recent` as a 4th MV target).
- Rollback: `RENAME` back (`trades_hot` → `trades_hot_v2`, `trades_old` → `trades`), re-attach MVs to `trades`, flag off; < 5 min, data written to `trades_hot` in between must be copied back (delta by slot range).
- Expected: single-mint read rows 20-250x lower (ft-1 A/B), trades on disk 283 → ~170 GiB (ordering -38 %, codecs -10 %, FixedString later), Blob parts 1,365 → ~15, timeouts → < 50/day, disk busy < 25 %. Validation: the before/after table in §T.

### Phase 4: candles and aggregation redesign (2-3 weeks)
- Candle chain (§K): create `candles_1m_v2` (month partitions) fed from `candles_1s`; create 5m/15m/1h; seed from the existing `candles_1m` for history (one pass, not from trades); switch `TERMINAL_CANDLE_*` reads; retire `candles_1m_mv` off trades and the Blob re-seed; add `version` and the partition-swap repair job; add the exec-fee/priced/uniq-traders states to `mint_daily` (new MV version + one rebuild of the last 60 days from `trades_hot`); add the trader-first projection on `trader_pnl_daily` (`ALTER TABLE ... ADD PROJECTION` + `MATERIALIZE PROJECTION`, ~10 GiB); drop `idx_trader` from trades afterwards; replace the `txs_undecodable` mutation queue.
- Risk: medium; each table is a new object beside the old one. Rollback: read flags per rung. Expected: 1m parts 42k → ~17k/day then lower with 10 s flushes, 366 → 13 partitions, zero lightweight deletes, zero mutations, no Blob reads from candles, wallet PnL 4.5 M → < 50 k rows/call. Validation: candle parity check (old vs new rung, 1,000 random (mint, day) cells), `MutationTotalParts` rate = 0, `ops.v_ch_top_shapes_daily`.

### Phase 5: storage tiering and TTL (1 week)
- Nightly hot→cold copy job with parity + `DROP PARTITION`; TTLs: holder_state zero-balance 7 d, mint_daily 13 mo, transfers 60 d/13 mo, cold 13 mo; compaction of the existing `transfers` Blob dust (`OPTIMIZE ... FINAL` per partition, ~0.5 h each for the 300-part ones) or the same hot/cold split as trades; `wallet_transfers` TTL materialization.
- Risk: low. Rollback: job off. Expected: Blob parts 3,300 → < 100; transfers reads 12 M → ~10 k rows per mint; disk growth flat. Validation: `system.parts` per disk, `ops.ch_storage_snapshot`.

### Phase 6: replication (B) — when read availability becomes a product requirement
- Keeper (3 pods, own PDB), convert `trades_hot`, `trades_cold`, candles, rollups, state tables to `Replicated*` via `ATTACH`-based conversion (24.8 supports `convert_to_replicated` flag file per table on restart), add `clickhouse-1` on a second E4ps_v6 with its own P20, st-api reads via a headless service with `load_balancing=first_or_random` and a lag check.
- Risk: medium (a restart per table conversion); rollback: keep the non-replicated tables until the replica is verified. Validation: `ReplicasMaxAbsoluteDelay` < 10 s, read p95 on the replica ≤ writer.

### Phase 7: decommission
- Drop `trades_old`, `candles_1m` (old), `candles_1m_backfill_*`, `trade_rollup_5m` (never used), `idx_mint`/`idx_trader`, `trades_recent` if not needed, the `wt` leftovers, obsolete migrations recorded as retired (0036, 0092/0093 superseded by the new DDL records), the 848 detached dirs, and the `clickhouse-static-pv.yaml` drift.

---

## T. Validation plan

Each row is a query family or a system metric with the measured "before" (this audit) and the pass criterion. Measure with the ft-1 benchmark harness (`k8s/testing/benchmark`, workload built from prod `query_log`) for query families and with the `ops.*` rollups + Prometheus for system metrics, 24 h before and 24 h after each phase.

| Family / metric | Before (2026-09-30) | After Phase 1 target | After Phase 3 target | After Phase 4/5 target |
|---|---|---|---|---|
| raw counters per mint (`count/countIf/sum ... WHERE mint=?`) | 22.4k calls, 24.4 TiB, 8.7-20.8 M rows/call, p95 15 s, 2,600 timeouts | < 2k calls (young mints only), p95 < 1 s | rows/call < 200 k (ft-1: 3.16 M → 134 k), p95 < 0.5 s | same |
| exec-fee per mint | 27k calls, 9.8 TiB | rollup point read < 10 k rows | | 0 raw |
| min/max slot per mint | 7.2k calls, 5.7 TiB | 0 raw (rollup) | | |
| ATH raw `maxIf` | 2k calls, 1 TiB, 48 kills | < 100 calls/day | rows/call < 150 k | |
| tape page | 431 calls, 36 M rows/call, p95 3.8 s | | < 100 k rows/call, p95 < 100 ms | |
| wallet PnL per trader | 2.5k calls, 4.5 M rows/call | | | < 50 k rows/call (projection) |
| `coverage` / `creates` / `holder_book_meta` / `graduations` point reads | 54-68 k rows/call, 2.3 TiB/day total | < 3 k rows/call, < 0.15 TiB/day | | |
| `mint_daily` point reads | 158 k rows/call | < 10 k rows/call | | |
| chart read (candles_1m, 300 bars) | 20 k rows/call | | | < 600 rows/call |
| whole workload read bytes | 49.1 TiB/day | < 15 TiB | < 6 TiB | < 5 TiB |
| read amplification (rows read / rows returned) | 4,794x | < 1,000x | < 100x | < 50x |
| SELECT p50 / p95 / p99 | 7 / 132 / 879 ms | 5 / 80 / 500 | 4 / 40 / 300 | 4 / 30 / 200 |
| deadline kills (Code 159) | 2,800/day | < 500 | < 50 | < 10 |
| memory kills (241, incl. merges) | 3,087/7 d | < 100/7 d | < 10 | 0 |
| Azure GETs / bytes | 1.19 M / 2.3 TiB per day | 0.5 M | < 100 k / < 0.2 TiB | < 50 k |
| new parts/day | ~470k | ~470k | ~400k (trades 17k x 5 unchanged) | < 60k |
| merge write bytes/day | ~200 GiB | ~200 GiB | ~150 GiB | < 40 GiB |
| MutatePart events/day | ~190k | ~190k | ~190k | 0 |
| Blob parts | 3,300 (1,067 < 10 MiB) | 3,300 | ~15 (trades) | < 100 |
| trades on disk | 283 GiB | 283 | ~170 GiB | ~165 GiB |
| disk busy (io_time) avg / p95 | 65 % / 87 % | < 40 % | < 25 % | < 20 % |
| IOPS avg | 2,010 | < 1,200 | < 500 | < 400 |
| insert p95 | 69 ms | 69 | < 80 ms | < 80 ms |
| duplicate keys folded into MVs | 0.16 % of rows/day + replays | | 0 (token dedup, Phase 2) | 0 |
| rows lost per deploy | ≤ 100k | | 0 (Phase 2) | 0 |
| phantom rows visible | ~370/day permanent | | | 0 after judgment |
| candles_1m partitions / parts | 366 / 637 | | | 13 / < 30 |
| backups | none | nightly, restore-tested | | |

Example, family 1 (the exact statement is `trade_backfill.rs:4082-4119`'s counters SQL; replay 50 real (mint, bound) pairs stratified young/mid/old):
```
Before:  read_rows = 8.7 M avg (old mints 20 M+), latency p50 3.1 s, p95 15 s (killed)
After 3: read_rows = < 200 k, latency p50 < 100 ms, p95 < 500 ms   (ft-1 same-moment A/B: 3.16 M → 134 k rows, p95 12.6 s → 439 ms, deadline kills 2 → 0)
Improvement: rows -97 %, p95 -96 %, kills → 0
```

---

## Answer to the closing question

**What are we doing wrong today?** We store the most-read table in the order the chain produced it instead of the order the product reads it, we keep a 50 % dead-weight column in its sort key, we let every heal lane and history walk shatter the cold tier into thousands of frozen parts, we fan every 5-second flush into five aggregate tables without idempotency, we repair derived data with mutations and Blob-wide re-seeds, and we run ~1 M point lookups a day against tables tuned for scans. The disk is 65-87 % busy serving 4,800 rows for every row returned, and the node has no backup.

**What should change?** Mint-first trades split into a 60-day hot table and a month-partitioned, one-part-per-partition cold table behind a `Merge` view; `signature` demoted out of the key and stored as fixed bytes with codecs on every column; idempotent, contract-checked batching with MV-level dedup; rollups that answer every counter, fee and PnL question so raw scans are reserved for the current day and the tape; a candle chain (1s → 1m → 5m → 15m → 1h) with partition-swap repair instead of deletes; small tables tuned for point reads; backups, lane users, and the alert set in §P. A second replica when read availability becomes a product requirement; sharding only with a second chain.

**Why?** Because every measured cost (49 TiB/day, 2,800 kills, 470k parts, 200 GiB of merges, 1.2 M Blob GETs, 4.9 GB/day disk growth) traces to those specific shapes, and the fix for each was already rehearsed and measured on ft-1 or is a standard ClickHouse pattern with a bounded blast radius.

**What measurable improvement should we expect?** Reads -90 % (49 → ~5 TiB/day), single-mint rows -97 %, deadline kills -98 %, Blob GETs -95 %, parts -85 %, merge writes -80 %, trades storage -40 %, SELECT p95 132 → < 40 ms, disk busy 65 % → < 25 %, and a 12-month runway on the current node at 2x traffic.

**How do we migrate without disrupting production?** Backups first; then flags and small-table swaps (Phase 1-2, no downtime); then one 6-8 hour online copy with a ≤ 2 minute writer pause for the rename (Phase 3, full rollback by rename); then derived tables built beside the old ones and switched by read flag (Phase 4-5); replication last, only if wanted.

---

## U. Explicit unknowns and evidence index

**UNKNOWN (state what must be measured):**
- Source of the 9,025 `CANNOT_PARSE_INPUT_ASSERTION_FAILED` insert errors in 7 days (not in `query_log`; needs `text_log` at Debug for `HTTPHandler` or the indexer's insert error log).
- Which pod produces the $53/month internet egress on the ClickHouse node (needs VNet flow logs).
- Why the 09-26 12:00 → 09-29 20:00 pod flushed at ~1 s (needs the ReplicaSet/env diff for those pods; the manifest says 5000 ms).
- Real bytes written by lightweight-delete mutations (part_log reports hard-linked sizes; node write bytes of 550 GB/day include them but are not split).
- 30-day PVC growth (kubelet series start 09-16) and the 7-day deltas of `ClickHouseErrorMetric_*` (proxy 422 on range queries).
- Root cause of the AKS `provisioningState: Failed`.
- Live ConfigMap vs manifest for `clickhouse.yaml` (hand-applied; `max_server_memory_usage` 20e9 and cache 45 Gi match the live values, the sidecar does not exist).
- `wt` database contents (the `wt.token_identity`/`wt.fills` tables are read by st-api but are not in the `pulse` inventory the ops user can list; grants needed).
- Product answer to "does anyone need trades older than 13 months?" (drives the cold DROP policy; today nothing is ever deleted).

**Evidence (all under `architect/evidence/clickhouse-2026-09-30/`):**
- `ch-forensics.md`: every live system-table query result used in §B-§F, with timestamps.
- `audit-ingestion.md`: write pipeline, lanes, dedup model, 101 migrations, candle pipeline, backfill jobs, prod env flags (file:line).
- `audit-readpath.md`: every SELECT family by crate with guards, caches, drivers; candle and rollup ladders; client config.
- `audit-infra.md`: node/disk/Blob/network/cost inventory with the Azure and Prometheus commands.
- `audit-prior-docs.md`: what the earlier docs already established, what is live on prod, pending hand-run steps, doc drift.
- Prior program evidence: `solana-terminal/docs/architecture/clickhouse-remediation-log-2026-09.md`, `clickhouse-trades-resort-runbook.md`, `clickhouse-query-catalogue.md`, `architect/clickhouse-target-architecture-2026-09-18.md`, `architect/redesign/FINDINGS.md`.
