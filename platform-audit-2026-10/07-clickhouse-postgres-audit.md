# 07 — ClickHouse and PostgreSQL audit

Status: DRAFT · 2026-10-29 · stream 07 · Sources: backend `st-wt-audit-main` @ `d0dc05d9a`; prod images `5a5c9f8a6` / `b02340a44`; live telemetry 2026-10-29 17:55Z–18:20Z unless a window is stated. Raw outputs: `evidence/07-stores/` (file names carry the query and, for Postgres, the UTC time; ClickHouse files carry the UTC time on their first line).

Reused, not redone: `architect/clickhouse-optimization/` (`workload-map.md` §8, `LEDGER.md`, `final-production-clickhouse.md`), `architect/data-platform/clickhouse-architecture.md` and `storage-architecture.md`, `architect/database-architecture-audit.md`, `architect/postgres-production-hardening-plan.md`, `architect/db-pool-timeout-sell-path-diagnosis.md`, memories `clickhouse-*`, `ch-*`, `supabase-*`, `postgres-*`, `free-balance-*`. Where this document says "unchanged" it means I re-measured and the prior fact still holds.

## Summary

1. **ClickHouse has no backup and no replica** [Verified]: one pod `clickhouse-0`, one container, no CronJob, no sidecar, `system.backups` empty, `system.replicas` empty, no `Replicated*` table. 902 GiB of data (409 GiB on Azure Blob cold tier, 491 GiB on one 1 TiB managed disk). The backup stack is written in `k8s/frankfurt/data/clickhouse.yaml` but is not what runs (PA-07-01).
2. **The disk is filling by a different cause than the one the program watched.** `wallet_tracker` (a tenant added 2026-10-11, shares the `default` disk, never tiered) went from ~2 GB/day of new parts (10-25..10-28) to ~163 GB of new parts on 10-29 so far; local disk is 564 GB used / 445 GB free at 18:15Z. At the coordinator-verified ≈150 GB/day pace the disk is full in ≈3 days (PA-07-02). The cold-tier TTL does not apply to this database.
3. **Postgres restarted at 2026-10-29 14:54:14Z** [Verified: `pg_postmaster_start_time`, `pg_stat_statements_info.stats_reset` identical]. Since then 653 GiB were read from storage (`pg_stat_database.blks_read` 85.5 M blocks) against a 27 GB database with `shared_buffers` 2.5 GB. Two tables account for ~75 M of those blocks: `tracked_wallet_trades` (39.5 M heap blocks, 51.9 % hit) and `bot_trades` (35.9 M heap blocks, 65 sequential scans reading 134.8 M tuples). The "pool timed out" burst at 17:48–17:52Z fell inside this cold-cache window (PA-07-05, PA-07-06).
4. **The Postgres pool arithmetic does not close.** App pool maxima at current replicas total 176 client connections (st-api 2×18, ws-server 2×20, mcpd 2×20, botd 20, indexerd 20, labd 20; st-ai unknown) and 254 at HPA maxima, all sharing **20 server connections** in the Dedicated PgBouncer (20 `postgres` backends observed; memory 10-26 agrees). Server `max_connections` is 160 and is not the binding limit (PA-07-06).
5. **The three alerts you named are all real.** `SettledDaysHoldDuplicateKeys`: 13 days of `pulse.trades`, and 65 of 464 frozen (older than 60 d) trades partitions hold 2–14 active parts on Blob. `RollupDriftFromMintDaily`: candles_1m 1 day (trader_pnl_daily read 1 at 17:50Z and 0 at 18:05Z). `ClickHouseRawScanShareHigh`: 35.2 % (1 h) vs a 30 % threshold (PA-07-07..09).
6. **`ClickHouseSettingConstraintViolations` is one query**: wallet-tracker `legacy_fills_wallets` sets `max_execution_time = 30`, profile `wt_api` caps it at 10; 18–26 rejections every day since at least 10-23 (PA-07-10). A second silent failure, 288 syntax errors/day, comes from the holder-walk backfill candidate query: `... OFFSET 0SETTINGS ...` (PA-07-11).
7. **Read load is a third of the baseline** (93 TB on 10-23, 27–28 TB/day 10-26..10-28, 20.4 TB in the last 24 h) but one `trenchers` ClickHouse user carries writers, interactive reads, background reads and AI reads under one 56-slot concurrency cap; 66 queries were refused at 12:00Z today and 701 on 10-27 01:00Z (PA-07-04).
8. **The MCP `ch_query` role cannot see `wallet_tracker`, `wt`, `athprobe` or `scratch_*`** — 23 % of local bytes (PA-07-03). Every total in this document comes from the in-pod client as the full `trenchers` user.

## Scope and method

- ClickHouse: in-pod `clickhouse-client --readonly=2` (user `trenchers`, SELECT only) via `kubectl exec clickhouse-0`, helper wrote each result to `evidence/07-stores/ch-*.txt`. MCP `ch_query` was used once, to prove the visibility gap (`ch-mcp-visibility-gap_2026-10-29T18-20Z.txt`). My own diagnostic mistakes (a few failed system-table queries) appear in the 24 h error list under `trenchers`; ignore them.
- `system.query_log` and `system.part_log` retain **7 days** (earliest row 2026-10-23 00:00:00 for both). Growth beyond 7 d therefore comes from `ops.ch_parts_hourly` (the program's own hourly fold, since 2026-09-10) and from partition keys.
- Postgres: MCP `db_query` on `platform_production` as `ops_mcp_readonly`. That role is **not** a member of `pg_read_all_stats`, so `pg_stat_activity` shows state, wait events and transaction age only for its own sessions, and `pg_stat_statements` text is `<insufficient privilege>` for other roles' statements. Counters and timings are still visible. `pg_stat_statements` lives in schema `extensions`.
- Code: `crates/st-db`, `crates/st-indexer`, `crates/st-config`, `k8s/frankfurt/{data,apps,monitoring}` at `d0dc05d9a`. Prod runs `5a5c9f8a6` for indexerd/api/botd; I checked live behaviour in the query log before attributing a code defect to the live system.
- I ran no DDL, no write, no `SYSTEM`, no `OPTIMIZE`. Wide scans were avoided on `pulse.trades` and `wallet_tracker.raw_tx` (one aggregation on raw_tx hit the 3.73 GiB query memory cap and was abandoned).

---

## Part A — ClickHouse

### A1. Inventory

[Verified: `system.tables`, `system.parts`, `system.projection_parts`, `system.dictionaries`, 17:59–18:00Z; `evidence/07-stores/ch-tables-defs-tsv.txt`, `ch-tables-sizes.txt`, `ch-mvs.txt`, `ch-projections.txt`]

Server `24.8.14.39`, uptime 805,507 s (9.3 days) at 17:59:45Z. Databases: `pulse` (56 base tables), `wallet_tracker` (11 base tables, tenant), `wt` (13, legacy wallet-tracker tables), `ops` (8, program telemetry), `system` (logs), `athprobe`, `scratch_cg`, `scratch_ladder` (experiments). No dictionaries. One projection (`pulse.creates.p_by_creator`, 7.56 M rows, 357 MB). 20 materialized views (18 in `pulse`, 2 in `wt`), listed below.

Engine and layout of the tables that matter (partition / sorting key / TTL):

| Table | Engine | Partition | Sorting key | TTL | Rows | On disk | Parts | Ratio (uncomp:comp) |
|---|---|---|---|---|---|---|---|---|
| `pulse.trades` | ReplacingMergeTree | day (`block_time`) | slot, signature, event_index | 60 d → volume `cold` (policy `hot_cold`) | 2.351 B | 434.6 GB | 1,534 | 1.91 |
| `pulse.transfers_v2` | ReplacingMergeTree | day | mint, slot, signature, event_index | 30 d (block_time) → cold | 523 M | 54.7 GB | 4,145 | 2.45 |
| `pulse.trades_marks` | ReplacingMergeTree | day | mint, block_time, slot, signature, event_index | 30 d **delete** | 621 M | 52.1 GB | 208 | 2.81 |
| `pulse.transfers` | ReplacingMergeTree | month | mint, slot, signature, event_index | 45 d (ingest_time) → cold | 524 M | 38.2 GB | 118 | 3.52 |
| `pulse.trader_pnl_daily` | AggregatingMergeTree | month | mint, trader, day | none | 370 M | 35.9 GB | 75 | 1.98 |
| `pulse.holder_state` | ReplacingMergeTree | none | mint, owner | none | 345 M | 20.1 GB | 15 | 2.18 |
| `pulse.candles_1s` | AggregatingMergeTree | day | mint, ts | 30 d delete | 264 M | 18.4 GB | 214 | 2.21 |
| `pulse.candles_usd_1s` | AggregatingMergeTree | day | mint, ts | 30 d delete | 213 M | 16.5 GB | 212 | 2.03 |
| `pulse.candles_1m_prev_day8192` | AggregatingMergeTree | day | mint, ts | 365 d | 109 M | 8.2 GB | 742 | 2.04 |
| `pulse.cohorts` | ReplacingMergeTree | none | mint | none | 7.1 M | 7.0 GB | 17 | 1.45 |
| `pulse.candles_1m` | AggregatingMergeTree | month | mint, ts | 13 months | 105 M | 6.2 GB | 21 | 2.61 |
| `pulse.pool_candles_1s` / `_1m` | AggregatingMergeTree | day | mint, pool, ts | 30 d / 365 d | 60 M / 11 M | 4.0 / 0.8 GB | 78 / 47 | 2.9 / 2.7 |
| `pulse.trades_unpriced` | ReplacingMergeTree | day | mint, slot, signature, event_index, reason | 30 d delete | 36 M | 3.6 GB | 88 | 2.54 |
| `pulse.mint_daily` | AggregatingMergeTree | none | mint, day | none | 16.2 M | 2.9 GB | 9 | 1.44 |
| `pulse.creates`, `token_card`, `pools`, `coverage`, `wallet_links`, `graduations`, `fee_claims` ... | ReplacingMergeTree | none | mint / (mint,venue,pool) / wallet | none | 0.4–7 M each | 0.07–1.7 GB each | 7–13 | 1.1–1.8 |
| `wallet_tracker.raw_tx` | ReplacingMergeTree | `chain` | chain, wallet, height, signature | none | 235 M (239 M at 18:18Z) | 158.5 GB (150.75 GiB) | 30–34 | 6.39 |
| `wallet_tracker.wallet_tx` | ReplacingMergeTree | `chain` | chain, wallet, height, signature | none | 288 M | 37.5 GB | 22 | 3.07 |
| `wallet_tracker.legs` | ReplacingMergeTree | `chain` | chain, wallet, height, signature, asset | none | 191 M | 26.4 GB | 15 | 2.64 |
| `wt.fills` | ReplacingMergeTree | `intDiv(slot, 216000)` | wallet, slot, signature, leg_index | none | 10.5 M | 1.0 GB | **2,245** | 2.71 |
| `system.query_log` | MergeTree | – | – | 7-day retention | 39.7 M | 13.8 GB | 21 | 4.64 |

Materialized views and targets (`ch-mvs.txt`): trades → `candles_1s`, `candles_usd_1s`, `candles_q_1s`, `pool_candles_1s` and, through the `_1s`→`_1m` chain, `candles_1m`, `candles_usd_1m`, `candles_q_1m`, `pool_candles_1m`, `candles_1m_day_high`, `candles_1m_last_close`, `mint_price_summary`; plus `mint_daily` (five writers: `mint_daily_mv`, `_high_mv`, `_gfee_mv`, and the two `_backfill_` MVs), `trader_pnl_daily_mv`, `trades_marks_mv`. `wt.user_daily_mv`, `wt.user_wallet_position_mv` on the legacy fills. [Verified]

Settled design facts, unchanged from `final-production-clickhouse.md`: ReplacingMergeTree on `trades` with **three** replacement-key columns; correctness for counters comes from `mint_daily` plus a daily confirm job against `trades FINAL`, not from the table engine. The raw `trades` row is 185 B compressed (434.6 GB / 2.351 B), compression ratio is only 1.91 because the sorting key starts with `slot, signature` (high-entropy) — a point already recorded in the program's schema stage S, not re-argued here.

### A2. Volume, three ways

[Verified: `ch-volume-three-ways.txt`, `ch-parts-by-disk.txt`, `ch-df-data-volume*.txt`, `ch-disks.txt`, 17:59–18:15Z]

| Quantity | Value | Meaning |
|---|---|---|
| Logical (uncompressed) active data | 2.61 TiB (pulse 1.40, wallet_tracker 1.10, system 0.11) | what the application would see if it were raw |
| Compressed active data | 900.9 GiB | what the columns cost |
| On disk (active parts incl. marks) | 902.4 GiB: **Azure Blob 408.9 GiB (5,531 parts)**, **local `default` 491.3 GiB (5,502 parts)** | physical |
| Local filesystem | `/dev/sdb` 1008 GiB, 564 GiB used, 445 GiB free (56 %) at ~18:15Z; of the 564: store 512 GiB, Blob cache 46 GiB | what the P30 volume actually holds |
| Filesystem cache `blob_cached` | 44.95 GiB, 19,379 segments | local copy of cold reads |
| Logical bytes *processed* by SELECTs | 20.4 TB in 24 h (14.3–27 TB/day 10-26..10-29), vs data size 2.6 TiB | a full logical scan of the whole store every ~3 hours |

Tiering: only `pulse.trades` (357 GiB), `transfers_v2` (49 GiB), `transfers` (2.2 GiB) and `wallet_transfers` live on Blob. **`wallet_tracker` (208–211 GiB), `pulse.trades_marks`, the 1 s candles and all state tables are on local disk only.** The volume is PVC `clickhouse-data-clickhouse-0` 1 Ti (`managed-premium`, PV `clickhouse-data-restored-pv`), resized online from 512 Gi on 10-28 (memory `clickhouse-p20-disk-expand`). `1,119 detached parts of 0 B` (coordinator) are harmless leftovers.

Active parts across all databases: 11,033 (5,531 on blob + 5,502 default). `pulse.transfers_v2` alone has 4,145 parts in 921 partitions, max 622 in one partition; `pulse.trades` 1,534 parts, max 107 per partition; `wt.fills` 2,245 parts for 10.5 M rows (a partitioning defect already recorded in the program's inventory).

### A3. Growth

[Verified for the 7-day figures from `ch-growth-newpart-bytes-per-day.txt` (`ops.ch_parts_hourly`) and `ch-wt-growth-24h-by-day.txt` (`system.part_log`); the coordinator supplied PVC usage 470 GB (10-22) → 445 GB (10-28 18:10Z) → 600 GB (10-29 18:10Z). The `df` figures above (564 GB used) differ from the PVC figure because of how each is sampled; both show the same direction.]

New-part bytes per day (compressed; merges and TTL removal not subtracted), 7-day average vs the last 24 h:

| Table | GB/day 7 d | GB last 24 h | Note |
|---|---|---|---|
| `trades_marks` | 12.8 | 2.0 | one-off relayout/refill on 10-27..28 inflated the 7 d figure |
| `transfers_v2` | 7.3 | 0 | migration/backfill finished |
| `trades` | 4.7 | 4.4 | 18.4 M rows / 17,219 parts in the last 24 h; ~0.6–1.2 M rows/h |
| `cohorts` | 4.2 | 2.4 | steady-state rewrites of 7 M rows |
| `holder_state` | 2.2 | 1.4 | |
| `mint_daily`, `trader_pnl_daily` | 1.5, 1.4 | 1.3, 1.3 | |
| `candles_1m`/`1s`/`usd_1s`/`pool_1s` | ~1 each | 0.4–0.8 | |
| **`wallet_tracker.raw_tx`** | 1.3–1.8 (10-25..10-28) | **122.7 on 10-29 (calendar day so far)** | backfill burst |
| `wallet_tracker.wallet_tx` + `legs` | ~2 + ~1.5 | 22.6 + 18.1 | |

Pulse steady growth is ≈ 20–25 GB/day of new compressed bytes, of which `trades` TTL moves ≈ 4.7 GB/day to Blob after 60 days; the net local growth from `pulse` is small. **The `wallet_tracker` burst is 7–40× larger than any other table**: `wt_walker` wrote 631 GiB uncompressed into `raw_tx` in 24 h (coordinator; my query-log figure is 662 GB: 10,994 inserts × 60.3 MB, 160.6 M rows) and `raw_tx` grew from 235.1 M rows at 17:59Z to 239.1 M at 18:18Z. [Verified]. Why the compressed growth (~150 GB/day) is so far below the written bytes (631 GiB): ratio 6.39 on `raw_tx` plus ReplacingMergeTree merges replace duplicates (part_log shows `RemovePart` 473.7 GB for `raw_tx` on 10-29 against 122.7 GB new, i.e. merges discard large volumes, so the walker is re-inserting rows it already wrote) [Inferred]. Whether the burst ends on its own is **[Unknown]**: the walker's backlog size is not visible from ClickHouse (what would settle it: the walker's own progress gauge in `wallet_tracker.watermarks` read by the owner, and the walker manifest `k8s/frankfurt/apps/st-wallet-tracker-walker.yaml`).

### A4. Insert profile

[Verified: `ch-insert-profile-24h.txt`, `ch-insert-profile-7d.txt`, `ch-insert-failures-7d.txt`; window: `system.query_log`, QueryFinish plus exceptions, 24 h = 2026-10-28 18:00Z–10-29 18:00Z, 7 d = since 10-23 00:00Z]

Users: `trenchers` (st-indexerd, st-api, st-botd writers), `wt_live`, `wt_walker`, `wt_api`, `wt_schema` (wallet-tracker), `ops_mcp_ro`, `grafana_ro`. **Async insert is not used anywhere** (`Settings['async_insert']='1'` count = 0 for every row; `AsynchronousInsertQueueSize` 0). All writes are client-batched synchronous inserts.

Top inserts, last 24 h (n, rows/insert, bytes/insert, p50/p95 latency ms, failures):

| Target (user) | Inserts | Rows/insert | Bytes/insert | p50 / p95 | Failed |
|---|---|---|---|---|---|
| `wallet_tracker.watermarks` (wt_live) | 178,676 | 1 | 22 B | 1 / 2 | 0 |
| `wallet_tracker.wallet_tx` (wt_live) | 77,200 | 14 | 9.3 KB | 3 / 7 | 0 |
| `wallet_tracker.legs` (wt_live) | 69,906 | 5 | 2.0 KB | 3 / 6 | 0 |
| `pulse.token_completeness` | 26,715 | 4 | 277 B | 1 / 4 | 0 |
| `pulse.holder_book_meta` | 19,170 | 17 | 1.9 KB | 1 / 4 | 0 |
| **`pulse.trades` + 14 MV targets** | **18,775** | **5,822 written** (≈1,000 trade rows) | **1.45 MB** | **644 / 899** | 0 |
| `pulse.holder_state` | 18,125 | 1,492 | 201 KB | 2 / 9 | 0 |
| `pulse.pools` | 17,624 | 294 | 67 KB | 2 / 7 | 0 |
| `pulse.transfers` | 16,982 | 249 | 65 KB | 3 / 7 | 0 |
| `wallet_tracker.raw_tx` (wt_walker) | 10,994 | 14,604 | **60.3 MB** | 512 / 1,113 | **11** |
| `wallet_tracker.legs` / `wallet_tx` (wt_walker) | 11,046 | 10,294 / 14,678 | 4.3 / 9.5 MB | 31 / 65 | 0 |
| `pulse.trader_pnl_fp` + `trades` | 219 | 11,263 | 2.7 MB | 974 / 1,486 | 0 |

(≈ 45 distinct targets; full list in the evidence file.) Findings:

- **Batching is good on the heavy paths and poor on the light ones.** The trades path inserts ≈1,000 trade rows every 4.6 s (17,219 new `trades` parts in 24 h: one part per insert), which is fine. Seven small state tables (`watermarks`, `token_completeness`, `holder_book_meta`, `slot_expected`, `quote_price_log`, `creates`, `coverage`, `watermark`) take 11k–180k inserts/day of 1–17 rows each. `NewPart` count in the last 24 h is 983,365 (part_log): ≈ 11.4 parts/s, merged back by 378,819 merges/day. This is the "many tiny parts" shape that async inserts or a coalescing buffer would remove; I did not test either and do not claim a speedup. [Inferred]
- **Write fan-out per trade is 5.9×**: 109.3 M rows written for ≈ 18.4 M trade rows (`ops.ch_parts_hourly` `trades` NewPart rows 24 h = 18,405,746). Each trade costs one `trades` row plus rows in 14 other tables synchronously inside the insert, which is why one insert takes 644 ms p50. [Verified arithmetic]
- **Failures (7 d)**: `wt_walker` → `raw_tx` MEMORY_LIMIT_EXCEEDED, 17 in 7 d (11 in 24 h): the profile caps the query at 476.84 MiB (`max_memory_usage` 500,000,000 in `wt_walker`) and a 60 MB × 14.6k-row body needs 667 MiB. `trenchers` Code 202 TOO_MANY_SIMULTANEOUS_QUERIES (15 on 10-27, 123 on 10-25, 66 at 12:00Z 10-29). `wt.token_identity` binary-format truncations (CANNOT_READ_ALL_DATA / ATTEMPT_TO_READ_AFTER_EOF) at ≈2,700/day on 10-23..10-26, **none since 10-27**. The durable write log (issue 10, live since 10-23) is the safety net for `trenchers` inserts; the wallet-tracker tenant does not use it (not verified in code; **[Unknown]**: whether a failed `raw_tx` insert is retried with the same body — the part_log re-removal pattern above suggests re-insertion).
- No `DelayedInserts` (0 now, 0 in the hourly `metric_log` maxima), no `RejectedInserts` events recorded since boot; the part-count ceiling is not close (`transfers_v2` worst partition 622 parts, `parts_to_delay_insert` 1000 by default — I did not read this server's value; **[Unknown]**).

### A5. Read profile

[Verified: `ch-read-by-lane-24h.txt`, `ch-read-by-shape-24h.txt`, `ch-read-top-by-bytes-24h.txt`, `ch-read-top-by-count-24h.txt`, `ch-read-total-7d-by-day.txt`, `ch-read-top-by-bytes-7d.txt`]

Daily SELECT bytes (QueryFinish + exceptions, all users): 10-23 **93.0 TB**, 10-24 54.1, 10-25 50.6, 10-26 26.9, 10-27 28.4, 10-28 27.9, 10-29 14.6 (18 h). Last 24 h: 1.01 M SELECTs on 10-29 so far, 2.27 M on 10-28. This continues the program's trajectory (60.4 TB/day on 09-30, 80 TB/day on 10-03..05, 38.3 TB on 10-19).

By lane (`log_comment lane=`), last 24 h — all `user = trenchers` except where noted:

| Lane | SELECTs | Read TB | % bytes | p50 / p99 ms | Timeouts (159) | Azure GB |
|---|---|---|---|---|---|---|
| interactive | 201,956 | 9.67 | 47.4 | 13 / 320 | 195 | 4 |
| background | 1,138,352 | 8.54 | 41.9 | 6 / 642 | 193 | 672 |
| ai | 2,762 | 0.34 | 1.6 | 15 / 829 | 0 | 0 |
| writer (reads for the write path) | 33,006 | 0.02 | 0.1 | 4 / 41 | 0 | – |
| wt_walker (SELECT) | 43,642 | 0.20 | 1.0 | 4 / 1,405 | 306 | 0 |
| ops_mcp_ro / grafana_ro / wt_* | small | <0.06 | – | – | – | – |

By shape, last 24 h (top; `read_TB`, p99):

| Shape | Lane | Calls | TB | p50 / p99 ms |
|---|---|---|---|---|
| `tape_page` | interactive | 2,741 | 6.66 | 104 / 5,021 (165 timeouts) |
| `cohort_rederive` | background | 63,792 | 2.85 | 5 / 1,999 |
| `candle_backfill` | background | 5,365 | 2.32 | 2 / 16,266 |
| `top_traders` | interactive | 777 | 1.02 | 189 / 8,009 |
| `terminal_pools` | interactive | 953 | 0.71 | 12 / 5,002 |
| `candle_repair` | background | 7,621 | 0.61 | 24 / 9,308 |
| `cohort_backfill` | background | 157,626 | 0.52 | 28 / 560 |
| `search_mint_in` | interactive | 25,351 | 0.46 | 15 / 150 |
| `coverage_lookup` | background | 99,070 | 0.34 | 7 / 70 (120 timeouts) |
| `chart_1s` | interactive | 80,009 | 0.33 | 14 / 191 |

The top single query family: the `tape_page` statement `SELECT signature, ts, side_is_buy, trader, ...` — 878 calls, **7.2 GB read per call**, p50 2.3 s, p99 5.1 s, 165 failures (the 5 s interactive deadline) in one day; 36.5 G rows read. It is the program's issue 15 (tape page reads, "phases 1-3 + D1 left"). Over 7 days the same family read 24.7 TB. The cohort family (`cohort_backfill`, `cohort_rederive`, `cohort_birth`) read 23.2 + 19.8 + 14.9 + 8.0 TB in 7 days; 10-27 pace is ~1.1 TB/day after TRE-8136's steps (LEDGER issue 16), which matches 24 h `cohort_*` ≈ 3.4 TB here only if the 10-23..26 backfill is excluded — **[Unknown]** whether `cohort_rederive` (2.85 TB/day, 454 GB of Azure reads) has finished its part 2 re-derivation. `ath_candle_floor` is 8.3 + 4.7 + 4.4 TB over 7 d across three query hashes (issue 7, "not closed").

Memory: top shape p99 memory 931 MB (`candle_backfill`), 484 MB (`counters`-family), all inside the 1.5 GB interactive / 400 MB background profile ceilings except where timeouts fire first. 24 h `sum(memory_usage)` for `trenchers` SELECT: 5.0 TB-seconds-equivalent (not a meaningful unit; omitted from conclusions).

Which service issued what: the HTTP user agent is `clickhouse-rs/0.13.3` for every Rust client (indexerd, api, botd, wallet-tracker); the log field that identifies the caller is `log_comment` (`shape=<id> lane=<lane>`), not the user agent. All of st-indexerd, st-api and st-botd connect as `trenchers` (`system.users`, `ch-user-profile-map.txt`); only wallet-tracker has per-service users (`wt_live`, `wt_api`, `wt_walker`, `wt_schema`, `wt_legacy_ro`, `wt_backup`), plus `ops_mcp_ro` (readonly 2), `grafana_ro`. **The attribution of a given statement to indexerd vs api vs botd therefore needs `log_comment` shape id plus the code that owns the shape (`st_common::ch_shapes`); the query log alone cannot say.** [Verified]

### A6. Merges, mutations, parts, write amplification

[Verified: `ch-partlog-24h.txt`, `ch-merge-write-amp-7d.txt`, `ch-mutations-*.txt`, `ch-merges-now.txt`, `ch-active-parts-per-partition.txt`, `ch-metrics-now.txt`]

Right now (18:00Z): 1 running merge (`wallet_tracker.raw_tx`, 8 parts, 12.4 GiB, 4 % at 34 s), 0 running mutations, 0 pending (`is_done` = 1 for all 24 h of entries), `BackgroundMergesAndMutationsPoolSize` 64, hourly maximum of busy merge tasks 13. No `MemoryTracking` pressure at server level (7.4 GB of 20 GB; hourly max 19.2 GB at 14:00–16:00Z).

Part-log, last 24 h (`system.part_log`):

| Event | Count | GB |
|---|---|---|
| NewPart | 983,365 | 183.7 |
| MergeParts | 378,819 | 1,030 (read 4,572) |
| MutatePart | 13,329 | 497.7 |
| RemovePart | 1,375,148 | 1,563 |
| errors | 0 | – |

Bytes written by background work are **8.3× the bytes of new data** (merge 1,030 + mutate 498 against new 184). Per table, 7-day (new GB → merge GB, ratio): `wallet_tx` 37 → 499 (13.4×), `legs` 29 → 436 (15×), `raw_tx` 130 → 547 (4.2×), `trades` 32 → 162 (5.1×), `mint_daily` 9.9 → 108 (10.9×), `candles_1m_day_high` 2.3 → 86 (36.9×), `transfers` 2.4 → 42 (17×). The mutation write is the candle repair program: UPDATE mutations on `candles_1s` (2,191 parts, 184 GB), `candles_usd_1s` (2,045, 162 GB), `candles_1m` (253, 68 GB), `candles_usd_1m` 27 GB, `candles_q_1s` 22 GB: 100 mutations each in the retained window, 10-21 to 10-29 08:18Z. `pulse.txs_undecodable` receives one `ALTER ... UPDATE` per claim/outcome (3,921 `MutatePart` events/24 h, ~100 mutations kept): a row-state machine (`claimed:<uuid>` → `still_undecodable`) implemented as mutations, which is not what mutations are for (each rewrites a part; the table is tiny so the cost is the metadata churn, not bytes). `mint_daily` had 100 UPDATE mutations between 10-25 19:40Z and 10-27 15:00Z, and 383,613 `MutatePart` events in 7 d — completed.

Coordinator's numbers for the same window (MutatePart 463 GiB, MergeParts 963 GiB, NewPart 173 GiB, RemovePart 1.43 TiB) agree within the clock offset (their window ended 18:10Z, mine 18:00Z); I cite both.

### A7. Disk, memory, I/O pressure

- **Disk**: see A2/A3. 56 % used, 445 GB free; the program's design rule ("move_factor 0.10, ~100 GiB free") is not the near-term constraint; the wallet_tracker burst is. The tiering policy moves parts only when free space falls below 10 % — and then only `hot_cold` tables: `wallet_tracker.*` has no `storage_policy`, so it cannot be evicted to Blob by that rule (`ch-tables-defs-tsv.txt`: policy empty for every `wallet_tracker` and `wt` table). [Verified]
- **Memory**: live `max_server_memory_usage` = **20,000,000,000** (`/etc/clickhouse-server/config.d/memory.xml`), pod limit 24 Gi, `kubectl top`: 22,652 Mi; cgroup used 24.00 / 24.00 GiB (includes page cache); `MemoryResident` 6.76 GiB. The manifest on `main` says 40 GB / 48 Gi on the E8ps_v6 node ("REQUIRES THE E8ps_v6 POOL ... ONE quiet-window restart"): **not applied**. Node `aks-chpoole4-…vmss000000` is the 32 GB node (`OSMemoryTotal` 31.28 GiB). The wallet_tracker tenant therefore runs on the old sizing. (PA-07-12)
- **Disk I/O**: node `10.224.1.38` (= the chpoole4 node; `kubectl get node` InternalIP) device `sdb`: 24 h mean busy 17.6 %, 24 h maximum 5-min window 95.8 %, 15-min average now 34 %. That is a single P30 (premium SSD, 5,000 IOPS / 200 MB/s class as documented in `clickhouse-p20-disk-expand`; the P30 numbers are from that note, **not measured here**). The previous incident class was "disk 97 % busy" on the old node. [Inferred that the peak coincides with merge/mutation bursts; not correlated hour by hour.]
- **Azure cold reads**: since boot `AzureGetObject` = 14.0 M, 15.2 TB read from Blob, 46.5 TB from the local cache; last 24 h hourly Azure GET peak 137,327 and 270 GB at 20:00Z 10-28, typical 1–8 GB/h. Cache is 45 GiB. [Verified]
- **Concurrency**: `Query` metric: hourly max 11–28, avg 0.4–1.5; spike to **63 concurrent queries at 12:00Z** (average 4.1) with 66 TOO_MANY_SIMULTANEOUS_QUERIES and 212 timeouts that hour; 701 refusals at 01:00Z 10-27.

### A8. Settings constraints (ClickHouseSettingConstraintViolations)

[Verified: `ch-profile-elements.txt`, `ch-user-profile-map.txt`, `ch-constraint-violations-7d.txt`, code]

Profiles: `default` (user `trenchers`: 56 concurrent per user, `max_execution_time` default 600 and ceiling 1800, `max_memory_usage` default 4 GB ceiling 4.5 GB, `max_memory_usage_for_user` 12 GB); `st_interactive` (24 concurrent, 30 s, 1.5 GB, 2 GiB read cap, 40 M rows) and `st_background` (4 concurrent, 300 s, 400 MB, 8 GiB read cap, 120 M rows, `max_threads` 1, `priority` 10) exist as profiles, but **`trenchers` inherits `default`**; the lanes are applied per query through `SETTINGS`/URL options (`guard_settings_lane` in `trade_backfill.rs`) and the `max_concurrent_queries_for_user` of the lane profile is not enforced by a per-lane user. The 56 cap is one pool for writers, interactive, background and AI (PA-07-04).

Code 452 in 7 days: **one query**, 18–26 per day, every day, from `wt_api` with `log_comment = wt:legacy_fills_wallets` (`crates/st-wallet-tracker/src/service/legacy_copy.rs:231-237 @ d0dc05d9a`): `SETTINGS max_threads = 1, max_execution_time = 30` against profile `wt_api` with `max_execution_time` 10 and constraint `max 10`. The query never starts, so the wallet-copy list (P-5) is never read by `wt_api`; hourly cadence. One further 452 on 10-28 from `ops_mcp_ro` (`max_memory_usage` above 4.5 GB; a human diagnostic). The alert's description is accurate; no data is lost, the legacy-fills copy feature does not progress (impact **[Unknown]**: the feature's owner). Separately, **Code 62 syntax error, 218–293 per day since ≥10-23, every five minutes**: `shape=holder_book lane=background`, the candidate list for the holder backfill (`holder_walk/lanes.rs:481-493`) renders `... LIMIT {limit} OFFSET {offset}{guard}` where `ch_mem_guard()` returns a string that starts with `SETTINGS` (no leading space; `trade_backfill.rs:1742-1749`), producing `OFFSET 0SETTINGS max_threads = 1, ...`. Not covered by any alert (Code 62 is not in the 452 rule). Live on the deployed image (query log). (PA-07-11)

### A9. The alerts firing now

[Verified: `prom_query` 18:05Z, rule files `k8s/frankfurt/monitoring/{consistency,clickhouse-program}-alerts.yaml`]

| Alert | What it measures | Value now | Evidence |
|---|---|---|---|
| `SettledDaysHoldDuplicateKeys` (critical, no pager) | J9, a daily pass in indexerd: for sampled settled days, physical rows vs distinct replacement keys beyond 500 ppm. `st_indexer_integrity_duplicate_days{table}` | `table="trades"` = **13** | gauge on pod `st-indexerd-…692q4`. Parts: of 464 `pulse.trades` partitions older than 60 d, 399 have 1 part, **65 have 2–14 parts, all on `blob`** (804 parts), e.g. 20260704 (2 parts, 22.5 M rows, 3.9 GB), 20260705 (12 parts, 27.6 M rows), 20260707 (14 parts). [`ch-trades-frozen-partitions.txt`, `ch-trades-partition-summary.txt`]. |
| `RollupDriftFromMintDaily` (critical) | J9: compare a mint-prefix slice of each rollup with `pulse.mint_daily` for every retained closed day; missing day counts | `rollup="candles_1m"` = **1**; `trader_pnl_daily` = 0 now (the alert listing at 17:50Z had both) | `st_indexer_integrity_rollup_drift_days` 18:05Z. Which day: **[Unknown]** — indexerd logs for "integrity" returned no lines for the last 36 h (the report is a gauge, not a log line). |
| `ClickHouseRawScanShareHigh` (warning) | share of per-mint rollup answers in state `unavailable` (fell through to the whole-history `pulse.trades WHERE mint=?` scan), 1 h, >30 % with traffic > 0.01/s | **35.2 %** (unavailable 0.882/s of 2.506/s; served 1.580/s; zero 0.044/s) | `st_indexer_rollup_answer_total{state}` rate 1 h. The rule comment says prod without `CH_ZERO_AUTHORITATIVE` sits near 15 %. |
| `ClickHouseSettingConstraintViolations` (warning) | `increase(ClickHouseErrorMetric_SETTING_CONSTRAINT_VIOLATION[1h]) > 0` | ~1 per hour | see A8 |

What the dups mean and don't mean: the rule description says duplicates on a Blob-resident partition never merge (TTL moves each part separately, ReplacingMergeTree merges only within one disk/volume), so every read needs `FINAL` or a dedup subquery. The runbook (`docs/runbooks/data-integrity-dedup-repair.md`) lists the repair as owner-run `dedup trades <day> --apply`; as of this audit it has not been run for 13 days. 65 multi-part frozen partitions vs 13 flagged days is consistent with the runbook note that "most July trades days sample clean" (a partition can have two parts without duplicate keys). [Inferred] Impact on exactness: bots/UI numbers that use `mint_daily` (built from de-duplicated writes + daily confirm) are not affected; any raw read of those 13 days without FINAL over-counts. Candles_1m drift of 1 day is a rollup hole or inflation of unknown sign — the rule description says either "a replayed trade folded twice" or "a missing day".

### A10. Trading-critical versus analytical coupling

[Verified from code/manifests/telemetry; reasoning flagged]

The memory-recorded rule (`clickhouse-redesign-decisions.md`) that no ClickHouse sits on the bot decision path is partly an *aspiration* (LEDGER U2: "CI fails if st-botd's dependency tree gains clickhouse" — APPROVED, DEFERRED). What I can establish from the live system:

- **One ClickHouse server, one data volume, one background merge pool, one `trenchers` user (56-query cap), one 20 GB server memory cap.** The real-time write path (`persist_insert lane=writer`, 199,317 inserts/24 h, p50 2 ms, `trades`+MV insert p50 644 ms) and the heavy analytical reads (tape pages 7 GB/call, cohort rederive, ATH floor, candle backfill) contend for: (a) the 56 concurrent query slots (66 refusals at 12:00Z, 701 on 10-27 — the refused statements at those times have empty `tables` and could be inserts or selects; the stored exception does not say which; **[Unknown]**); (b) the 32 GB node's page cache and disk; (c) merges, which give each trades part a 5.1× rewrite. A merge/IO spike or a memory squeeze delays inserts and the `trades`→MV chain, which delays candles, `mint_daily` counters and the chart.
- **Shared by design**: the 15 MVs run inside the trades insert. A slow MV (e.g. the `mint_daily` AggregatingMergeTree target, 5 MV writers) slows the whole insert; the insert is the only copy of the data until the durable write log drains.
- **What is protected**: the durable write log (`st-indexerd-chlog` PVC 64 Gi, issue 10) absorbs ClickHouse unavailability — no acknowledged write lost, with S4 hard-fault tests pending Anand's go. Bots read Postgres and in-memory state (the decision path is the indexer's cache; `st-botd` does not hold a ClickHouse client — I did not re-verify the dependency tree, citing LEDGER U2 as the claim and `architect/botd-scaling/`).
- **What is coupled by data**: live counters (volume, fees, holders ratio) are CH-derived (`mint_daily`) and are inputs to bot gates (the `cohort` gate: 51 of 505 live bots, LEDGER Dec-12; global fees paid, LEDGER solving 02). Their *reads* are the 35 % raw-scan fallbacks (A9). So analytical-class volume (counters rebuild, ATH, coverage) does feed trading-class decisions, through slow lookups with a 5 s/30 s deadline; a failed lookup returns "unavailable" and the gate falls back (not traced here).
- **Isolation that exists**: wallet-tracker has its own CH users with their own quotas (`wt_live` 11 concurrent, `wt_api` 56, `wt_walker` 10, `wt_legacy_ro` 3); isolation that does not: they share disk, merges and memory with `pulse` (the 1.10 TiB logical `wallet_tracker` data sits beside the trading store).

### A11. Read amplification and repeated historical scans

[Verified numbers; causes from the program's catalogue]

- Bytes processed are 7.7× the compressed store per day (20.4 TB / 2.6 TiB logical = 7.8×; versus 900 GiB compressed = 23×). Uncompressed *read_bytes* in `query_log` is logical bytes after decompress; physical Azure bytes are 650 GB/24 h; Blob GETs 14 M since boot.
- Repeats: `cohort_backfill` 157,626 calls/day and `cohort_rederive` 63,792 calls/day, each ≈ 10–46 MB; `tape_page` re-reads a page's trades; `coverage_lookup` 99k calls/day; `chart_1s` 80k; 89,754 calls/day of the `pulse.coverage` slot-gap probe (the `SELECT slot FROM (SELECT have_from AS slot FROM pulse.coverage WHERE mint = ...` family, 250 GB/day) — the largest *call count* single-statement family. These are the same targets as the program's open issues (7, 12, 13, 15, 17). I did not re-derive their root causes.
- Raw-scan fallback is 35 % of rollup answers; ClickHouse reports `read_rows` 36.5 G for the tape statement alone in a day.
- Repeated-history writes: the candle repair mutates ~460 GB/day of already-written candle parts (A6); the wallet walker re-inserts historical wallet transactions (A3).

### A12. Backups and replication

- **Backups: none** [Verified]. Evidence: StatefulSet `clickhouse` has exactly one container `clickhouse` (`clickhouse/clickhouse-server:24.8.14.39`); no CronJob named backup (live CronJobs: `clickhouse-workload-rollup`, `st-ai-lab-cycle`, `st-ai-summary-prewarm`, `treasury-sweep`); `/etc/clickhouse-server/config.d/` has no `wallet-tracker-backup.xml` (the manifest on main mounts it); `system.backups` has 0 rows; no `VolumeSnapshot` objects. The manifest `clickhouse.yaml:1617-1628` (Altinity clickhouse-backup sidecar, hourly incremental / daily full) and `:1397-1414` (named collection `wt_backup`, container `ch-backups`, CronJob `clickhouse-wt-backup`) describe a state that is not deployed. The program's P1 ("Azure done 10-01: ch-backups container, soft delete 14 d, versioning, snapshot; rollout + drill = hand steps") is confirmed as *Azure side only*. Same finding as the 2026-09-05 adjudication; unchanged for 54 days.
- **What survives a loss**: the 409 GiB on Blob is the only data off the VM disk, and it is partial (trades/transfers only); Blob soft delete protects deletion, not a corrupted or lost local part set. A disk loss loses ~491 GiB: candles, `mint_daily`, `trader_pnl_daily`, `holder_state`, `cohorts`, token cards, the full `wallet_tracker` tenant. Recomputability: `trades`/`transfers` on Blob can reseed `mint_daily` and candles (days of work, the program's backfill jobs), but the wallet-tracker data requires re-walking RPC history (Helius credits are already firing `HeliusCreditsProjectedExhaustion`).
- **Replication: none** [Verified: `system.replicas` 0 rows, no `Replicated*` engine, one cluster row]. Single point of failure: pod, node, disk. Pod restart takes the whole read/write path down; `terminationGracePeriodSeconds` 300 and `shutdown_wait_unfinished` 10 are the only softening.

### A13. wallet_tracker tenant

[Verified: `ch-disk-totals.txt`, `ch-wt-modified-24h.txt`, `ch-wt-growth-24h-by-day.txt`; plus coordinator]

`wallet_tracker` = 207–211 GiB on `default` only, 734 M rows across `raw_tx` 239 M / `wallet_tx` 292 M / `legs` 195 M; **modified in the last 24 h: raw_tx 98.7 GiB, wallet_tx 23.9 GiB, legs 18.1 GiB (140.7 GiB)**. Part count is small (15–34 parts per table, single partition `chain`), meaning every merge rewrites a large share of the table (12.4 GiB merge now in flight; merge/new ratio 4–15×). The uncompressed → compressed ratio of 6.39 on `raw_tx` is the reason local bytes are lower than write bytes.

`wt_walker` quotas (profile `wt_walker`): 10 concurrent, 500 MB `max_memory_usage` (ceiling 1 GB), 120 s; its inserts (60 MB each) exceed that memory (MEMORY_LIMIT_EXCEEDED, A4) and its 2 s `Select` deadline timed out 306 times in 24 h (Code 159 `maximum: 2`). The tenant was added with an assumed small volume; the manifest comment ("tenant shares the 'default' disk, owner decision 2026-10-13") records the sharing decision, not a volume estimate.

---

## Part B — PostgreSQL (Supabase `platform_production`)

### B1. Facts about the instance

[Verified: `pg-settings-version-ext_2026-10-29T18-08Z.txt`]

PostgreSQL 17.11 (aarch64), 27 GB database, 147 tables, 416 indexes in `public`, extensions: pg_stat_statements (schema `extensions`), pgcrypto, uuid-ossp, supabase_vault. `max_connections` 160 (3 reserved), `shared_buffers` 2.5 GB, `effective_cache_size` 7.5 GB (so ≈ 8–10 GB RAM; the compute size is **[Unknown]**: the Supabase API is outside my access; the 2026-09-02 note says "Small→Large resize"), `work_mem` 12 MB, `statement_timeout` **120 s**, `idle_in_transaction_session_timeout` **0** (disabled), `lock_timeout` 0, `wal_level=logical`, `synchronous_commit=on`, `track_io_timing=off`. Role connection limits: `wt_app` 25, `wt_shared_ro` 6, `ops_mcp_readonly` 10, all others unlimited.

**Restart**: `pg_postmaster_start_time()` = 2026-10-29 14:54:14.32Z, and `pg_stat_statements_info.stats_reset` = 14:54:14.27Z. All cumulative counters in this part cover 3 h 15 min, not a lifetime. The cause of the restart is **[Unknown]**: candidates (planned compute change or maintenance, crash) can be separated by the Supabase project log / `query_logs` for the postgres service around 14:54Z; I did not use the Supabase management MCP (CONVENTIONS lists `db_query` only). Previous restart on record: 2026-09-02 planned resize, 56 s (`architect/db-pool-timeout-sell-path-diagnosis.md`).

### B2. Schema inventory (sizes)

[Verified: `pg-table-sizes_2026-10-29T18-07Z.txt`]

| Table | Total | Heap / Index | Rows (reltuples) | Family |
|---|---|---|---|---|
| `tracked_wallet_trades` | 14.5 GB | 7.5 / 7.0 GB | 19.8 M | tracked-wallet feed (written by? see B6) |
| `bot_notifications` | 4.07 GB | 1.49 / 2.59 GB | 5.2 M | bot UI events |
| `bot_trades` | 3.81 GB | 1.96 / 1.85 GB | 3.0 M | **bot ledger** |
| `bot_trades_accounting_audit` | 1.23 GB | 0.56 / 0.67 GB | 2.56 M | audit copy, 0 writes since restart |
| `bot_gate_stats` | 1.11 GB | 0.46 / 0.68 GB | 4.26 M | gate counters (hotfix 10-26) |
| `portfolio_snapshots` | 675 MB | 295 / 380 MB | 2.48 M | **derived history** |
| `bot_sell_claims` | 420 MB | 222 / 199 MB | 1.65 M | sell dedup claims (insert+delete) |
| `ai_interactions` | 298 MB | 35 / 9 MB | 35 k | **~262 MB TOAST/other**; 114 live rows by stats |
| `bot_trade_failures` | 211 MB | 115 / 95 MB | 636 k | **ledger of failures** |
| `sol_usd_minute` | 90 MB | | 1.1 M | price cache (duplicated in CH `pulse.sol_usd_minute`) |
| `tracked_wallets` | 78 MB | 58 / 20 MB | **2,688 rows** | 22 KB/row |
| `exec_attempt` / `exec_fee_leg` / `fee_ledger` | 74 / 6 / 43 MB | | 206 k / 31 k / 113 k | **fees** |
| `bot_config_history` | 59 MB | | 28 k | bot audit |
| `bot_tx_attempts` | 57 MB | | 99 k | **tx attempts / unresolved index** |
| `wallet_balances` | 19 MB | 18 MB | **1,959 rows** | 9.5 KB/row |
| `wallet_token_accounts` | 16 MB | 15 MB | 689 rows | |
| `bots` / `bot_positions` / `users` | 8.8 / 2.3 / 2.2 MB | | 3,312 / 2,192 / 2,846 | **core state** |
| `bot_points`, `user_points`, `bot_points_awards` | 1.9 / 1.4 / ~0 MB | | 1,783 / 1,221 | **points** |
| `wallet_deposits`, `bot_funding`, `bot_wallets`, `treasury_sweeps`, `rakeback_accruals`, `orders`, `trades`, `dca_leg_settlements` | 10–19 MB or less | | tens to tens of thousands | **wallet ledgers** |

The rest (100+ tables) are < 5 MB: AI (`ai_*`), social/arena/callouts, MCP, private chat, X handles, whitelist, quests. `_sqlx_migrations` has 243 rows.

**Bloat** [Inferred; `pgstattuple` is not installed and I did not install it]: three hot-update tables carry disproportionate heap per live row: `tracked_wallets` 58 MB for 2,688 rows (22 KB/row), `wallet_balances` 18 MB for 1,959 rows (9.5 KB/row; 200,526 updates in 3 h), `wallet_token_accounts` 15 MB for 689 rows. `bot_gate_stats` was 738k dead tuples/872 MB on 10-26 (memory `supabase-pooler-gate-stats-hotfix`) and is now 458 MB heap for 4.26 M rows (113 B/row — healthy), with 291,017 dead tuples now (6.4 %) and autovacuum last ran 17:29Z. `bot_sell_claims` 1.65 M rows with a delete-heavy pattern, 6,346 dead vs 5,552 live per stats. The autovacuum threshold is the default 0.2 scale factor; for a 4 M-row table that waits for 850 k dead tuples. Numbers for tables with `n_live_tup` of 0 are untrustworthy after the restart (e.g. `bot_trades` live 10,502 vs 3.0 M reltuples).

**Index review** [`pg-unused-indexes_…txt`]: zero scans in 3 h on 8 indexes > 20 MB (tracked_wallet_trades_pkey 594 MB, `bot_trades_accounting_audit` run index 517 MB, `bot_notifications` ×2 685 MB, `tracked_wallet_trades_tracker_idx` 146 MB, `bot_trades.idx_bot_trades_paper_close_window` 123 MB, ...). The window is 3 h after a restart, so this is a **candidate list**, not proof. `tracked_wallet_trades_tracker_idx (tracked_wallet_id)` is structurally redundant with the unique index `(tracked_wallet_id, signature)` — the leftmost column is the same. `bot_notifications` carries 10 indexes (2.59 GB of index over a 1.49 GB heap), 5 of them overlapping on `(user_id, bot_id, ...)` / `(user_id, id DESC)`. Every index on `bot_notifications` is paid on each insert (17,918 inserts in 3 h).

### B3. Connections, pooler and the live incident

[Verified: `pg-activity-snapshot_…`, `pg-pool-metrics_…`, manifests, `crates/st-db/src/pool.rs`, `crates/st-config/src/lib.rs:1474-1479`]

Path: services → Supabase **Dedicated Pooler (PgBouncer, transaction mode, port 6543)** → Postgres. sqlx pool settings in `pool.rs:55-59`: `acquire_timeout` **5 s**, `statement_cache_capacity(0)`, idle 600 s, max lifetime 1800 s. Defaults: `max_connections` 20, `min_connections` 5. Overrides in manifests: **only st-api** (`ST__DATABASE__MAX_CONNECTIONS=18`, `MIN=6`). Wallet-tracker pods use separate `WT_DATABASE_URL` with pool sizes 1–2 (`WT_PG_POOL_MAX=2` for the walker) and role `wt_app` (limit 25).

| Service | Replicas now (HPA range) | Pool max each | Max client connections |
|---|---|---|---|
| st-api | 2 (2–3) | 18 | 36 (54) |
| st-ws-server | 2 (2–3) | 20 default [Inferred: no override in manifest] | 40 (60) |
| st-mcpd | 2 (2–4) | 20 default [Inferred] | 40 (80) |
| st-botd | 1 | 20 | 20 |
| st-indexerd | 1 | 20 [Inferred] | 20 |
| st-labd | 1 | 20 [Inferred] | 20 |
| st-ai (asyncpg), alt-fleetd, treasury-sweep, other ad-hoc pools (`repo_*` with 1–2) | – | unknown | **[Unknown]** |
| **Sum** | | | **176 now; 254 at HPA max; excludes st-ai/alt-fleetd** |

Server side: **20 `postgres`-role backends observed (18:08:58Z)**, consistent with the 20 pooler server connections recorded on 10-26; `pg_stat_database.numbackends` 36 (including `wt_app` 8, `wt_shared_ro` 3, `ops_mcp_readonly` 5, `pgbouncer` 2, PostgREST 1, pg_cron 1, exporter 1, pg_net 1). `max_connections` 160 is not the limit; the **20-connection pooler pool is** — 176+ client connections multiplex over it. I could not read `SHOW POOLS` (no PgBouncer admin access in scope), so `default_pool_size`/`reserve_pool` are **[Unknown]** and the "20" is inferred from the backend count and the 10-26 memory.

Statistical load on those 20 slots (pg_stat_statements, role `postgres`, since 14:54Z = 11,700 s): 66,433 s of statement time = **5.7 average concurrent active statements**, 1.23 M calls (105/s), `max_exec_time` 119.7 s (the statement timeout). Plus `pg_stat_database.active_time` 106,453 s = 9.1 sessions active on average over all roles. `idle_in_transaction_time` 10,071 s (0.86 sessions idle-in-transaction on average, across all roles; the `idle_in_transaction_session_timeout` is 0).

Heaviest statements (text hidden for most; numbers visible), role `postgres`:

| calls | total s | mean ms | max ms | disk blocks read | what we can say |
|---|---|---|---|---|---|
| 73,844 | 34,166 | 463 | 119,653 | 27.6 M (211 GiB) | 61.7 M rows returned (835/call); 51 % of all statement time; text hidden |
| 33,810 | 8,340 | 247 | 46,171 | 12.5 M | single-row result; high block reads per call (369) |
| 288 | 7,530 | **26,145** | 118,876 | 8.5 M | 160,920 rows; 288 calls = one per ~40 s |
| 54,068 | 5,390 | 100 | 14,602 | 4.0 M | |
| 11,296 | 3,234 | 286 | 9,453 | 2.0 M | 178 MB WAL |
| 333 | 1,714 | 5,146 | 47,399 | 2.0 M | `WITH trade_source AS (SELECT CASE WHEN t.paper_confirmed_at IS NOT NULL OR t.paper_profit_version IS NOT NULL ...` — bot trade list/summary (visible text) |
| 2,294 ×2 | 514 + 469 | 224 / 204 | 3,438 / 1,245 | | `SELECT count(*) FROM bot_trades t JOIN bots b ... bot_id = ANY($1) AND created_at >= ...` and the bot trade list query: 451 M buffer hits each, i.e. 197k buffers touched per call |
| 173,208 | 471 | 2.7 | 157 | 190 k | **1,062 MB of WAL**: the hot single-row write path |
| 2,143 | 776 | 362 | 5,920 | 800 k | 2.06 M rows written, **1,178 MB WAL** |

Table-level I/O since restart (`pg-statio-hot-tables_…`): `tracked_wallet_trades` read 39.5 M heap blocks (**301 GiB**, hit rate 51.9 %; 247 k index scans, 2 seq scans reading 20.7 M tuples); `bot_trades` 35.9 M heap blocks (**274 GiB**, 65 sequential scans reading 134.8 M tuples, 8.9 M index scans); `tracked_wallets` 1.5 M; `bot_gate_stats` 0.95 M; `bot_tx_attempts` 0.7 M blocks with 822 seq scans reading 64.4 M tuples on a 99 k-row table; `rakeback_accruals` 824 seq scans, 48.7 M tuples on 54 k rows; `fee_ledger` 96 seq scans, 11 M tuples.

**Tie to the live incident** [Verified timestamps; mechanism Hypothesis]:
- 17:48:16–17:48:55Z st-api pod `5gcrt`: "pool timed out while waiting for an open connection" in the tuner scheduler, the wallet-meta batched flush (3 consecutive failures; "tracked-wallet balances are NOT being persisted"), and position-card trade fetch.
- 17:52:29Z st-botd: "sell executed on-chain but persistence failed; reconciliation needed" ×2 (signatures `paper-sell:…`, i.e. **paper** trades), and "dormancy clock sweep: list_dormant_in_region failed". No lines newer than 17:52:29Z in either service up to 18:11Z (queries are newest-first, limit 3).
- At 18:10Z the st-api pool is not saturated (sizes 17/17, idle 13 and 17) and botd 20 with 17 idle. The pool gauge (10 s sampler, `pool.rs:85-`) is the right alert signal; I did not pull its 17:40–17:55 history (could be done with `prom_query_range` on `st_db_pool_connections`, **not collected** — left for the next pass).
- Candidate mechanism: after a 14:54Z restart the page cache is cold; `bot_trades` and `tracked_wallet_trades` queries read from disk (211 GiB for one statement alone); queries take 0.2–26 s; each holds one of the 20 pooler slots for its duration; client pools (5 s acquire) time out first. The statement-time arithmetic (5.7 concurrent average against 20 slots, with bursts of the 288-call 26 s statements and the 333-call 5 s statement) leaves headroom on average and none during bursts. This is a **Hypothesis**; what settles it: PgBouncer `SHOW POOLS`/`SHOW STATS` (`cl_waiting`, `maxwait`) around 17:48Z, or the pooler logs, neither of which this role can read.
- A second contributor to cache pressure *is this audit*: `ops_mcp_readonly` ran a 80.4 s query reading `tracked_wallet_trades` (`select user_id, mint, count(*) ... from tracked_wallet_trades where user_id=…`; 24.6 MB WAL, the page-hint-bit write after a cold read) and 25,215 statements/2,838 s in the window — 3.7 % of all statement time. These connect directly (`74.162.155.245`), not through the pooler, so they take no pooler slot but compete for I/O and cache. The precise time of the 80 s query is not recorded by pgss. I flag this so the incident is not attributed solely to application load; I cannot place the query at 17:48Z. [Unknown]

### B4. Long transactions and locks

`pg_locks` at 18:09:59Z: 117 locks, **0 ungranted**; `deadlocks` 0 since restart; `temp_files` 0. `pg_stat_database`: `xact_commit` 2.17 M (185/s), `xact_rollback` 9,799 (0.45 %), `sessions` 1,506 in 3 h with 4 abandoned and 5 fatal. I cannot see `xact_start` for other roles' sessions (privilege), so *long open transactions cannot be listed*; the aggregate `idle_in_transaction_time` (10,071 s) says there is on average 0.86 session sitting idle in a transaction. In `pg_stat_statements`, `BEGIN`/`COMMIT` calls are 8,195 each against 1.23 M statements, i.e. 0.7 % of statements run in explicit transactions via the pooler. Max statement time 119.7 s = `statement_timeout` (120 s): statements are being killed at the cap (`max_exec_time` for the top statement 119,653 ms; also 118,876 ms).

### B5. Per-row writes and write amplification

The known one: `PgBotGateStatsRepo::upsert_batch` — fixed by hotfix #4022 (10-26) into 1,000-row `unnest` batches (`repo_bot_gate_stats.rs:78 chunks(UPSERT_CHUNK)`). Counters now: `bot_gate_stats` 2,008,924 updates in 3 h (172 updates/s, 34 % HOT), 42,797 inserts, 2.06 M index scans — the batching removed the idle-in-transaction pin but not the write rate: ~2 M row-updates in 3.25 h on a 4.26 M-row table. Row-count amplification is intrinsic to hourly-bucket-per-bot-per-gate counters. [Verified counts; mechanism of the rate: Inferred.]

Others found (loops of one SQL statement per row inside one transaction through the pooler; `crates/st-db/src`, code-read only, not measured per call):

| Site | Pattern | Frequency | Assessment |
|---|---|---|---|
| `repo_bot_notifications.rs:105-125` (`insert_batch` or similar) | `begin()` then `for r in rows { INSERT INTO bot_notifications (...) }` — N round trips inside one transaction | 17,918 inserts/3 h (~1.6/s), 10 indexes per row | the same shape as the hotfixed one; transaction length = N × RTT. P2. |
| `repo_trackers.rs:343-360` | `begin()`; `for row in rows { INSERT INTO tracked_wallets ... }` | import path (623 inserts in 3 h) | low rate; same shape. P3. |
| `repo_trackers.rs:1140-1165` | **already batched** into two arrays (balance, last-active) in lock order | continuous | correct pattern. Yet `tracked_wallets` shows 473,893 updates / 3 h on 2,688 rows (176 updates per row), `wallet_balances` 200,526 updates (102 per row) | the high frequency is the cost, not the shape. P3. |
| `repo_exec_ledger.rs:149`, `repo_user_feature_flags.rs:100`, `repo_arena.rs:1363/1584`, `repo_mcp.rs:657/769` | small loops over a handful of legs / flags | low | acceptable. |

Other write amplification visible: `bot_archive_requests` 36 rows with **7,883 updates** (219/row, 2 HOT) in 3 h — a polling updater, consistent with the open "paired-route leftovers block archive" (memory); `bot_points` 15,080 updates for 1,783 rows; `user_points` 10,129; `user_volume_daily` 10,123; `wallet_token_snapshots` 7,453. `bot_tx_attempts` shows 566 updates for 567 inserts with 822 seq scans reading 64 M tuples (a 99 k-row table without a usable index for some scan; the partial index `bot_tx_attempts_unresolved_idx` is for `resolved_at IS NULL`; the scanning query is **[Unknown]**). WAL: top single statement 1,062 MB / 173,208 calls; 1,178 MB / 2,143 calls (bulk write of 2.06 M rows); total `postgres`-role WAL 2.84 GB in 3.25 h (≈ 0.87 GB/h; `max_wal_size` 4 GB).

**Tracked-wallet persistence is *supposed* to be off** (`TRACKED_TRADE_DB_WRITES=0` on st-api, live env checked; manifest comment "OFF since 2026-09-17, pulled during the st-api DB pool exhaustion incident, TRE-4492"), yet `tracked_wallet_trades` took **169,302 inserts in 3 h** (14/s) and is the table with the worst cold-read ratio. Whichever process writes (wallet-tracker `wt_app` with 2.18 M calls / 241 MB WAL is the candidate; the pgss rows hide text) is not st-api. [Verified count, writer **Unknown**.] The same table is 14.5 GB (19.8 M rows) of data that is a log of detected trades — a ClickHouse-shaped dataset by size and access pattern, kept in the correctness database.

### B6. Which tables are correctness-critical

Classification by loss consequence (what is irrecoverable, what is rebuildable). [Inferred from schema names and the program memories; none of these classifications changes anything.]

| Class | Tables | If lost/wrong |
|---|---|---|
| **Money and ownership** (irreplaceable) | `users`, `privy_wallets`, `bot_wallets`, `managed_wallets`, `session_wallets`, `wallets`, `bot_funding`, `bot_withdrawals`, `bot_sweeps`, `wallet_deposits`, `wallet_deposit_cursor`, `treasury_sweeps`, `orders`, `dca_leg_settlements` | user funds / refunds |
| **Bot ledger and positions** | `bots`, `bot_positions`, `bot_trades`, `bot_trades_accounting_audit`, `bot_trade_failures`, `bot_tx_attempts`, `bot_sell_claims`, `bot_config_history`, `bot_exit_only`, `bot_archive_requests`, `bot_archive_asset_transfers`, `exec_attempt` | PnL, fee accrual, double-sell protection (`bot_sell_claims`) |
| **Fees and rewards** | `fee_ledger`, `exec_fee_leg`, `rakeback_accruals`, `rakeback_claims`, `referrals`, `referral_earnings`, `tier_claim_grants` | owed money |
| **Points** | `user_points`, `bot_points`, `bot_points_awards`, `user_quest_awards`, `user_volume_daily` | rewards; `*_points` are updated 10–15 k times per 3 h by recompute |
| **Derived / rebuildable** | `bot_gate_stats`, `portfolio_snapshots`, `wallet_balances`, `wallet_token_accounts`, `wallet_token_snapshots`, `tracked_wallet_trades`, `tracked_wallets`, `bot_notifications`, `sol_usd_minute`/`sol_usd_hourly`, `ai_interactions` | UI/analytics; rebuild from chain/CH |
| **Config / flags** | `system_flags`, `runtime_config`, `user_feature_flags`, `bot_tuners`, `tuner_runs`, `login_whitelist`, `mcp_*` | behaviour |

Foot-guns inherited: `bot_trades.signature` for paper trades is `paper-sell:<hash>` (`paper-` prefix distinguishes paper from live inside the same ledger, see the query's `CASE ... signature LIKE $4`) — a paper/live mix in one table with accounting versions (`paper_profit_version`, `live_accounting` JSON in `rationale`) and several partial indexes keyed on JSON paths (`idx_bot_trades_buy_fee_recovery` filters on four JSON-path predicates). That is expensive to maintain and to reason about, but I did not evaluate correctness of the accounting itself (outside this stream; `free-balance-cost-lamports-gap` memory covers a known 47 % gap on `FREE_BALANCE`, not re-measured here).

---

## Part C — Data ownership

[Recommendations. Each row states where it lives today (evidence above), where it should live and why, what can be cached, what a stateful service should own. I do not recommend moving a family just to simplify a diagram; "stay" is the answer where the evidence does not support moving it.]

| Data family | Lives today | Should live | Why | Cacheable | Stateful-service owner |
|---|---|---|---|---|---|
| Raw trades (immutable events) | CH `pulse.trades` 2.35 B rows, hot 60 d local, then Blob | **stay in CH**; add backup; keep one canonical copy | append-only, scan-heavy, 435 GB; Postgres would not hold it | no (recent page only) | the indexer (single writer) |
| Per-mint counters, fees, volume (`mint_daily`) | CH AggregatingMergeTree, 5 MV writers | **stay in CH**, but the *read* should be served from indexer memory/Redis hot set with CH as the durable store | 35 % of rollup answers fall back to raw scan; counters feed bot gates | yes: immutable closed days; a bounded hot set for open day | indexer owns the open-day fold; CH owns closed days |
| Candles 1 s/1 m (+usd, quote, pool) | CH, 15 MV targets from trades; 30 d / 365 d TTL | stay in CH; stop mutating after the repair program | 460 GB/day of mutation rewrites, 5.9× write fan-out | yes: closed buckets are immutable (chart reads 80k/day) | indexer for the open bucket |
| Holder state, cohorts, token cards, creates, coverage | CH ReplacingMergeTree small tables (0.1–20 GB) | **stay in CH** for history; the *current-state* lookups (token card 145k/day, graduations 77k/day, creates 31k/day, holder meta 112k/day) belong in the indexer's in-process/Redis registry | these are key lookups of mostly-immutable rows; each costs a CH round trip and a 56-slot permit | yes (key → row, TTL by immutability) | indexer (already holds live state) |
| Wallet-tracker raw/normalized (`wallet_tracker.*`) | CH tenant on the same disk, 207 GiB, +150 GB/day now | **stay in CH but not on the trading volume**: separate server/disk (or at least own storage policy/volume + TTL) | different workload (PA-07-02/-13), different recovery objective, not tiered, 23 % of bytes and 6.4× ratio | n/a | wallet-tracker service |
| Tracked-wallet feed (`tracked_wallet_trades`, 14.5 GB) | Postgres | **CH (wallet_tracker or `wt`) for history; Postgres keeps only the user-facing recent window** | 19.8 M rows, 51.9 % hit, 301 GiB reads in 3 h; append-only log; not correctness-critical | recent window in Redis | wallet-tracker |
| Bot ledger (`bot_trades`, `bot_positions`, `bots`, `bot_sell_claims`, tx attempts) | Postgres | **stay in Postgres** (transactional, uniqueness, references; 2.4–3 M rows) | correctness-critical; needs ACID and unique constraints | no for writes; read-through cache for list queries is safe because rows are append-only after confirm | **botd should own writes** (single writer) — today st-api, botd, mcpd and labd all reach these tables through the same 20-slot pooler |
| Wallet balances, deposits, ledgers, fees, points, rakeback | Postgres | **stay in Postgres** | money; ACID | `wallet_balances`/`wallet_token_accounts` are caches of chain state (1,959 / 689 rows, 9.5–22 KB/row bloat): keep them out of the transactional database or in a table with a lower fillfactor and aggressive autovacuum; Redis is the natural home for a balance cache with a persisted checkpoint | a ledger service is **not** justified by the evidence; the existing repos are adequate once pooled correctly |
| Gate stats (`bot_gate_stats`, 4.26 M rows, 172 updates/s) | Postgres, hourly buckets per bot/gate | **in-memory aggregation in botd with periodic flush (already batched) + CH or a smaller rollup for history** | derived counters; 2 M updates / 3.25 h | n/a | botd |
| Notifications (`bot_notifications` 4 GB, 10 indexes) | Postgres | Postgres, trimmed: retention + fewer indexes; or CH/Redis stream for read-only history | 5.2 M rows × 10 indexes for a UI feed | recent unread count in Redis | st-api |
| Portfolio snapshots (675 MB), `ai_interactions` (298 MB), `sol_usd_minute` (90 MB) | Postgres | snapshots to CH/Parquet; AI logs to an AI store; SOL price: single source (CH has the same table) | derived/duplicated | yes | – |
| Feature flags, runtime config, whitelist | Postgres + in-process cache | stay | tiny, read-mostly | yes (already) | – |
| Sessions/WS rooms, pub/sub | Redis (stream 06) | Redis | ephemeral | – | – |

Conclusion for the diagram: the evidence does **not** support a new database for the trading ledger or a ledger microservice. It supports (1) backups and a second ClickHouse volume/server for the wallet-tracker tenant; (2) moving append-only logs (`tracked_wallet_trades`, `bot_trades_accounting_audit`, `portfolio_snapshots`) out of the transactional database; (3) giving each Postgres table a single writing service and bounding its pool share, because 176–254 client connections share 20 backends; (4) batching the three remaining per-row writers.

---

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-07-01 | P1 | Open (since 09-05) | ClickHouse has no backup and no replica; 902 GiB incl. whole `wallet_tracker`, candles, rollups on one disk; backup manifests exist but are not deployed | `ch-backups.txt`, `ch-replication.txt`, `ch-parts-by-disk.txt`; `kubectl get sts/cronjob`; `/etc/clickhouse-server/config.d` listing; `clickhouse.yaml:1397-1414,1617-1628 @ d0dc05d9a` |
| PA-07-02 | P1 | Open, new | `wallet_tracker` backfill burst: ~163 GB new parts on 10-29 vs ~2 GB/day before; PVC 445→600 GB in 24 h; 445 GB free ⇒ ≈ 3 days; database has no tiering policy | `ch-wt-growth-24h-by-day.txt`, `ch-wt-modified-24h.txt`, `ch-df-data-volume*.txt`; coordinator figures |
| PA-07-03 | P2 | Open | MCP `ch_query` (`ops_mcp_ro`) cannot see `wallet_tracker`/`wt`/`athprobe`/`scratch_*` (23 % of bytes): the ops console, Grafana and anyone using it under-count disk and queries; totals need the in-pod client | `ch-mcp-visibility-gap_…txt` |
| PA-07-04 | P2 | Open | One `trenchers` user (profile `default`, 56 slots) carries writers, interactive, background and AI; lane profiles `st_interactive`/`st_background` exist but are not bound to users; refusals 66 at 12:00Z, 701 on 10-27 | `ch-profile-elements.txt`, `ch-user-profile-map.txt`, `ch-toomany-by-hour-7d.txt`, `ch-concurrency-24h.txt` |
| PA-07-05 | P1 | Open | Postgres restarted 2026-10-29 14:54:14Z; cold cache: 653 GiB read from storage in 3 h; `tracked_wallet_trades` (51.9 % hit) and `bot_trades` (65 seq scans) dominate; cause of restart unknown | `pg-settings…`, `pg-statio-hot-tables…`, `pg-activity-snapshot…` |
| PA-07-06 | P1 | Open | Pool arithmetic: 176 (254 at HPA max) client connections over 20 pooler server connections; `acquire_timeout` 5 s; no per-service budget; live "pool timed out" at 17:48–17:52Z in st-api and st-botd (botd persist failures of paper sells) | `pg-pool-metrics…`, Loki 17:10–18:10Z, `pool.rs:55-59`, `st-config/src/lib.rs:1474`, `st-api.yaml:341-344` |
| PA-07-07 | P1 | Open | 13 settled days of `pulse.trades` hold duplicate keys; 65 of 464 frozen partitions have 2–14 parts on Blob; repair is owner-run and not run | `ch-trades-frozen-partitions.txt`, `prom st_indexer_integrity_duplicate_days`, `data-integrity-dedup-repair.md` |
| PA-07-08 | P1 | Open | `candles_1m` disagrees with `mint_daily` on 1 closed day (day unknown); `trader_pnl_daily` flickered to 0 | `prom st_indexer_integrity_rollup_drift_days` 18:05Z |
| PA-07-09 | P2 | Open | 35.2 % of per-mint rollup reads fall back to raw `pulse.trades` scans (threshold 30 %); `ath_candle_floor` 17.4 TB/7 d | `prom st_indexer_rollup_answer_total`, `ch-read-top-by-bytes-7d.txt` |
| PA-07-10 | P3 | Open | The only Code-452 source: `wt:legacy_fills_wallets` sets `max_execution_time=30` against `wt_api` ceiling 10; 18–26 rejections/day, never starts | `ch-constraint-violations-7d.txt`; `legacy_copy.rs:231-237` |
| PA-07-11 | P2 | Open | Holder-walk backfill candidate query is a syntax error every 5 min (`OFFSET 0SETTINGS`): `ch_mem_guard()` has no leading space; 288/day, not alerted | `ch-syntax-err-max-threads-7d.txt`; `lanes.rs:489`, `trade_backfill.rs:1748` |
| PA-07-12 | P2 | Open | Live CH sized 20 GB / 24 Gi on a 32 GB node; manifest on main says 40 GB / 48 Gi (E8ps_v6) and was never applied; cgroup 24.00/24.00 GiB | `ch-server-memory.txt`; `memory.xml`; `clickhouse.yaml:1-27` |
| PA-07-13 | P2 | Open | Background write volume 8.3× new data (merge 1,030 + mutate 498 GB vs new 184 GB per 24 h); `trades` insert fans out 5.9× over 14 MVs, p50 644 ms | `ch-partlog-24h.txt`, `ch-merge-write-amp-7d.txt`, `ch-insert-profile-24h.txt` |
| PA-07-14 | P2 | Open | Candle repair UPDATE mutations rewrote ~460–498 GB/day (candles_1s 172–184, candles_usd_1s 151–162); `txs_undecodable` state machine runs as `ALTER UPDATE` (3,921 MutatePart/day) | `ch-mutate-part-sources-24h.txt`, `ch-mutations-*.txt` |
| PA-07-15 | P2 | Open | `wt_walker` `raw_tx` inserts hit the profile memory cap (476.84 MiB) 11×/24 h, SELECT deadline 2 s timed out 306×/24 h; walker re-inserts rows that merges discard (473.7 GB removed vs 122.7 GB new) | `ch-insert-failures-7d.txt`, `ch-select-errors-24h.txt`, `ch-wt-growth-24h-by-day.txt` |
| PA-07-16 | P2 | Open | Interactive tape pages read 7.2 GB/call (6.66 TB/day = 33 % of reads); 165 deadline failures/day | `ch-read-top-by-bytes-24h.txt`, `ch-read-by-shape-24h.txt` |
| PA-07-17 | P2 | Open | `tracked_wallet_trades` (14.5 GB, 19.8 M rows) in the correctness database gets 14 inserts/s although st-api writes are off; writer unidentified | `pg-table-sizes…`, `st-api` env, `pg-statio…` |
| PA-07-18 | P2 | Open | Per-row INSERT loops inside one transaction through the pooler in `repo_bot_notifications.rs:105-125` (and `repo_trackers.rs:343-360`); `bot_gate_stats` still 172 updates/s after the batching hotfix | code @ `d0dc05d9a`; `pg_stat_user_tables` |
| PA-07-19 | P2 | Open | Bloated hot-update tables: `tracked_wallets` 22 KB/row, `wallet_balances` 9.5 KB/row, `wallet_token_accounts` 22 KB/row; autovacuum default 0.2 | `pg-table-sizes…` |
| PA-07-20 | P3 | Open | Index excess: `bot_notifications` 10 indexes (2.59 GB), `tracked_wallet_trades_tracker_idx` redundant; 8 indexes > 20 MB with 0 scans in 3 h (candidate list only) | `pg-unused-indexes…` |
| PA-07-21 | P2 | Open | Seq scans on small tables: `bot_tx_attempts` 822 scans/64 M tuples, `rakeback_accruals` 824/48.7 M, `fee_ledger` 96/11 M; `bot_trades` 65/134.8 M | `pg-statio-hot-tables…` |
| PA-07-22 | P3 | Open | `idle_in_transaction_session_timeout` = 0 on the shared role (idle-in-transaction 10,071 s in 3 h; `statement_timeout` 120 s kills statements at the cap) | `pg-settings…`, `pg-activity-snapshot…` |
| PA-07-23 | P2 | Open | The PG role used for observation cannot read other roles' sessions or query text: `pg_stat_activity` and `pg_stat_statements` are blind for the `postgres` role (all application traffic) | `pg-pgss-by-role…` |
| PA-07-24 | P3 | Open | Async insert unused; 11 parts/s from small tables; 11,033 active parts; `transfers_v2` 4,145 parts/921 partitions; `wt.fills` 2,245 parts for 10.5 M rows | `ch-insert-profile-24h.txt`, `ch-active-parts-per-partition.txt` |
| PA-07-25 | P3 | Open | Query/part logs retain 7 d only; no 30-d insert or read history except the program's own `ops.*` hourly tables | `ch-qlog-range.txt`, `ch-partlog-range.txt` |

## Measurements not available (and the safe way to collect each)

| Missing | Why | Safe collection |
|---|---|---|
| PgBouncer `SHOW POOLS`/`SHOW STATS` (client waiting, max wait, server pool size) | not exposed to the audit role | owner reads it through the Supabase dashboard or a pooler-admin role at the next burst; or `pooler` logs |
| Per-statement text and session state for role `postgres` | `ops_mcp_readonly` is not in `pg_read_all_stats` | grant `pg_read_all_stats` to the audit role (owner action), or run `SELECT * FROM pg_stat_activity` from a role that already has it |
| Cause of the 14:54:14Z Postgres restart | outside the allowed tool list | Supabase project logs / events for 14:54Z |
| `st_db_pool_connections` history at 17:40–17:55Z | not pulled | `prom_query_range` (one call) |
| Walker backlog / end of the `wallet_tracker` growth | not visible from CH | owner reads walker progress; `wallet_tracker.watermarks` + walker logs |
| Which statements were refused for TOO_MANY_SIMULTANEOUS_QUERIES (insert vs select) | `ExceptionBeforeStart` rows have empty `tables` and no `log_comment` | `system.query_log` `query_kind` is `Insert` only after parse; compare `ProfileEvents` or add a client counter |
| `parts_to_delay_insert`, `parts_to_throw_insert` on this server | not queried | `SELECT name,value FROM system.merge_tree_settings` (read-only) |
| `pgstattuple`/real bloat | extension not installed, install forbidden | read-only estimate with the standard `pg_stats`-based bloat query, or run `pgstattuple_approx` after the owner installs it |
| Which day `candles_1m` drifts and the sign | gauge only | the J9 job's per-day output (logs at INFO in indexerd at the next pass), or a bounded `mint_daily` vs `candles_1m` comparison per day (small, but I did not run the scan) |
| Disk IOPS/throughput against the P30 limits | only busy-time available | Azure Monitor disk metrics via `infra_storage` |

## Unresolved questions

1. Is the `wallet_tracker` burst bounded (a one-off backfill) or the new steady state? If it is steady, the single disk is not a plan.
2. Why does the walker discard ~4× what it writes (473.7 GB `RemovePart` vs 122.7 GB `NewPart` on `raw_tx`)? Re-insertion of overlapping ranges or ReplacingMergeTree dedup?
3. Which process writes 14 rows/s to `tracked_wallet_trades` while `TRACKED_TRADE_DB_WRITES=0`?
4. Was the 14:54Z Postgres restart planned (compute change) and is the compute size now what the Supabase project shows?
5. Is the PgBouncer server pool size 20 for role `postgres` fixed by plan tier, or tunable?
6. Does `st-botd` have a ClickHouse client in its dependency tree? (LEDGER U2 is "approved, deferred", unverified at `d0dc05d9a` in this stream.)
7. What does `st-ai` (asyncpg) set as its pool size?
8. For `RollupDriftFromMintDaily` on candles_1m: missing day or inflated day?

## Reproducible commands/queries (read-only)

ClickHouse (in-pod, SELECT only; replace as needed; expected shape in parentheses):

```
kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -- \
  clickhouse-client --readonly=2 -q "SELECT database, formatReadableSize(sum(bytes_on_disk)) FROM system.parts WHERE active GROUP BY database"   # 8 rows
... "SELECT disk_name, sum(bytes_on_disk) FROM system.parts WHERE active GROUP BY disk_name"                      # blob ~409 GiB, default ~491 GiB
... "SELECT event_type, count(), round(sum(size_in_bytes)/1e9,1) FROM system.part_log WHERE event_time>now()-INTERVAL 1 DAY GROUP BY event_type"   # 5 rows
... "SELECT toDate(event_time) d, round(sum(read_bytes)/1e12,1) FROM system.query_log WHERE type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select' AND event_time>=today()-6 GROUP BY d ORDER BY d"   # 7 rows, 14-93 TB
... "SELECT extract(log_comment,'shape=([a-z0-9_]+)') shape, count(), round(sum(read_bytes)/1e12,2) FROM system.query_log WHERE event_time>now()-INTERVAL 1 DAY AND query_kind='Select' AND user='trenchers' GROUP BY shape ORDER BY 3 DESC LIMIT 20"
... "SELECT toDate(event_time) d, user, log_comment, count() FROM system.query_log WHERE exception_code=452 AND event_time>now()-INTERVAL 7 DAY GROUP BY ALL"   # one family: wt:legacy_fills_wallets
... "SELECT partition, count() parts, groupUniqArray(disk_name) FROM system.parts WHERE active AND database='pulse' AND table='trades' AND partition < toString(toYYYYMMDD(today()-60)) GROUP BY partition HAVING parts>1"   # 65 rows
... "SELECT profile_name, setting_name, value, min, max FROM system.settings_profile_elements ORDER BY 1,3"
... "SELECT count() FROM system.backups" ; "SELECT count() FROM system.replicas"   # 0 ; 0
```

Prometheus: `st_indexer_integrity_duplicate_days{table}`, `st_indexer_integrity_rollup_drift_days{rollup}`, `sum by (state) (rate(st_indexer_rollup_answer_total[1h]))`, `st_db_pool_connections{namespace="trenchers"}`, `rate(node_disk_io_time_seconds_total{instance="10.224.1.38:9100",device="sdb"}[5m])`.

Postgres (`db_query`, `platform_production`; every query is read-only, avoid scanning `tracked_wallet_trades`/`bot_trades` — the cluster is cache-cold and shared with production):

```
SELECT pg_postmaster_start_time(), (SELECT stats_reset FROM extensions.pg_stat_statements_info);
SELECT r.rolname, sum(calls), round(sum(total_exec_time)/1000) FROM extensions.pg_stat_statements s JOIN pg_roles r ON r.oid=s.userid GROUP BY 1 ORDER BY 3 DESC;
SELECT relname, heap_blks_read, idx_blks_read, seq_scan, seq_tup_read FROM pg_statio_user_tables JOIN pg_stat_user_tables USING (relid, relname, schemaname) ORDER BY heap_blks_read+idx_blks_read DESC LIMIT 14;
SELECT usename, application_name, state, count(*) FROM pg_stat_activity GROUP BY 1,2,3;
SELECT datname, blks_read, blks_hit, xact_commit, xact_rollback, deadlocks, idle_in_transaction_time FROM pg_stat_database WHERE datname=current_database();
SELECT count(*) FILTER (WHERE NOT granted) FROM pg_locks;
```

Raw outputs: `/home/anand/TrenchersAI/architect/platform-audit-2026-10/evidence/07-stores/` (`ch-*.txt`, `pg-*_2026-10-29T18-*Z.txt`, `ch-mcp-visibility-gap_2026-10-29T18-20Z.txt`).
