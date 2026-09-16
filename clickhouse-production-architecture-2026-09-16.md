# ClickHouse Production Architecture — Reads, Writes, Storage, Cache, Queries (2026-09-16)

**Source of truth for the ClickHouse workload architecture as of 2026-09-16. Adds the measured query layer that [clickhouse-storage-architecture-final.md](clickhouse-storage-architecture-final.md) (2026-09-05) could not reach (`system.query_log` was unreachable in that pass) and confirms its §18 verdict — "the largest Blob-read lever is query shape, not storage" — with numbers, then goes one step further: the sort key of `pulse.trades` is the root cause, and the fix is a re-sort, not a cache or tiering change.**

| | |
|---|---|
| **Scope** | ingestion → writes → parts → merges → placement → cache → Blob → queries → consumers, measured live |
| **Inputs** | prod `system.*` tables via the ops MCP (read-only), Prometheus, cAdvisor/node-exporter, `az` (storage account), `origin/main @ 73e8f3b8` (the deployed image), `k8s/frankfurt/data/clickhouse.yaml` |
| **Production footprint** | read-only; nothing changed in ClickHouse. Code and manifest changes are in `solana-terminal` PRs (Phase 1). Phase 2 is a change window. |
| **Relationship to prior docs** | supersedes [clickhouse.md](clickhouse.md) §"workload" and the storage-final §2/§6/§10 attribution model where they conflict; keeps its residency, backup and multi-node conclusions. The repo copy of this document is `solana-terminal/docs/architecture/clickhouse-workload-audit-2026-09-16.md`. |

Every claim is tagged:

| tag | meaning |
|---|---|
| **FACT** | read directly from a system table, a metric, a manifest or the source |
| **OBSERVATION** | a measured number over a stated window |
| **INFERENCE** | derived from facts by arithmetic or a verified mechanism |
| **HYPOTHESIS** | plausible, not proven here |
| **RECOMMENDATION** | what to change, and why |

Unless stated, "24h" means the 24 hours ending 2026-09-16 ~11:30 UTC and
"7d" the seven days before that.

---

## 1. Executive summary

1. **FACT.** `pulse.trades` (1.50 B rows, 238 GiB, 482 daily partitions, 1,620
   parts, 138 GiB of it on Azure Blob) is sorted `ORDER BY (slot, signature,
   event_index)`. **95% of the bytes read from it are `WHERE mint = ?`**, which
   matches no sort-key prefix. The only reader the sort key serves is the
   once-per-restart catch-up `WHERE slot > ?`.
2. **FACT (EXPLAIN indexes=1).** A single-mint query touches **1617/1617 parts and
   190,974/190,974 granules** before the bloom filter, and **226 parts /
   10,649 granules (~87 M rows)** after it. Mints interleave by slot, so a
   granule that "contains the mint" still has to be read whole for 1–3 matching
   rows, and the bloom filter's 1% false-positive floor over 47 k index blocks
   adds ~15 M rows of pure waste per query.
3. **OBSERVATION.** The result is **93 TiB/day of physical reads to answer
   1.74 M queries**: 81 TiB from background reconcilers (2.2 qps) versus 12 TiB
   from everything user-facing (12 qps). The top three shapes read 21, 19 and
   18 TiB/day each and return one row per call.
4. **OBSERVATION.** **3,105 queries/day die at the 60 s server deadline** (Code
   159). Those failed queries alone pull **3.2 TiB/day from Blob**, 2.6× what
   all 1.74 M successful queries pull (1.2 TiB). 73% of Blob reads are work
   nobody receives.
5. **FACT.** The `pulse.mint_daily` rollup that was built to replace the #1
   shape (`rebuild_counters`, 28,866 calls + 705 timeouts/day, 23 TiB) **cannot
   serve it**: `st_indexer_mint_daily_fee_model_current = 0` because prod's
   MV cutover (2026-08-07) predates `FEE_MODEL_MIN_CUTOVER` (2026-08-14) and 15
   ledger days were seeded before the fee epoch. The gate is closed by
   construction, so every counter rebuild is a full-table scan.
6. **FACT.** Migration 0036 (the mint-ordered projection the previous audit
   prescribed on 2026-08-19) was never applied: `system.projection_parts` has
   no entry for `trades`. Migration 0028/0037 (creates/graduations) were.
7. **OBSERVATION.** The local P20 SSD is **saturated**: 1,961 read IOPS avg /
   3,780 p95 against a 2,300 IOPS cap, 145 MiB/s against 150 MB/s, 63% busy.
   It is not serving hot data; it is serving the 45 GiB blob cache (11.5 TiB/day
   of cache reads) and merges (556 GiB/day) for the scans above.
8. **OBSERVATION.** The write side creates **931 k parts/day** (10.8/s) from
   a 1-second flush timer across 19 tables, and merges rewrite **556 GiB/day
   for 13.5 GiB/day of new data (41× write amplification)**; `mint_price_summary`
   (85 MiB) is rewritten ~900×/day.
9. **FACT.** The blob account is **Hot tier** (verified with `az`), so Blob cost is
   transactions only (~3.3 M GET/day ≈ $44/mo) — the money is small; the
   latency, timeouts and SSD saturation are the real cost.
10. **RECOMMENDATION.** Two phases. **Phase 1 (app + env, no data surgery,
    days):** serve counters from the rollup's fee-independent tier, cancel
    abandoned HTTP queries server-side, floor the bundle scan at the anchored
    create slot, flush every 5 s instead of 1 s, and repair the fee gate.
    Expected: −55…−65 TiB/day of reads, −80% parts/merges, timeouts → near 0.
    **Phase 2 (the architecture fix, one change window):** rebuild
    `pulse.trades` as `ORDER BY (mint, slot, signature, event_index)` via
    copy-and-exchange. Expected: every remaining mint-keyed shape reads only
    its own granules (2,000× less), Blob reads → ~0, SSD back to <20% busy,
    the 60 d hot/cold tiering finally matches the access pattern.

What is **already correct** and should be left alone: the 3-tier design itself,
SLRU + passive-mode cache (it is doing its job: 71% byte hit rate under a
hostile scan load), the profile/constraint work, TTL-to-cold on `trades` and
`transfers`, `candles_*`/`holder_state`/`trader_pnl_daily` schemas (mint-first,
cheap), memory sizing (page cache 23.7 GiB, RSS 4.4 GiB, zero OOM restarts),
the P20 size (306 GiB free, ~70 days of runway at current growth).

---

## 2. Inventory (FACT unless noted)

### 2.1 Server and node

| item | value |
|---|---|
| ClickHouse | `24.8.14.39` (official image, pinned), single node, no replicas, no keeper |
| Pod | `clickhouse-0` (StatefulSet), running since 2026-08-26 07:02 UTC, 0 restarts |
| Node | `aks-chpoole4-…` E4ps_v6 (ARM), 4 vCPU / 32 GB, dedicated `workload=clickhouse` taint |
| Pod resources | requests cpu 2 / mem 24Gi, limits cpu 4 / mem 24Gi |
| Container memory | working set 21.9 GiB; ClickHouse RSS 4.43 GiB; OS page cache 23.66 GiB |
| CPU | 7d avg 1.36 cores, 7d max (5m) 3.37 cores; iowait ~6% per core |
| Containers in the running pod | `clickhouse` only — the `clickhouse-backup` sidecar in the manifest is **not running** (the StatefulSet was never re-applied per `clickhouse-backup-restore.md` §5) |
| Databases | `pulse` (Atomic, 31 tables), `wt` (present, 0 rows) , `system` |
| Users | `trenchers` (all app traffic, `default` profile), `ops_mcp_ro`, `st_ai_ro` (profile `st_ai_sql`) |

### 2.2 Disks and storage policy

| disk | type | size / used | role |
|---|---|---|---|
| `default` | local, PVC `clickhouse-data-clickhouse-0`, Azure P20 (512 GiB, 2,300 IOPS, 150 MB/s) | 503.65 GiB total, 197.40 GiB used (39.2%), 306 GiB free | hot parts, all non-tiered tables, **the blob cache**, system logs, tmp |
| `blob` | `azure_blob_storage`, account `trenchchcold`, container `ch-cold`, **Hot** access tier, Standard_LRS, StorageV2 | 160.5 GiB in 2,511 parts | cold parts of `trades` (>60 d) and `transfers` (>30 d) |
| `blob_cached` | `cache` over `blob`, path `/var/lib/clickhouse/blob_cache/`, `max_size` **45Gi**, SLRU (`slru_size_ratio 0.7`), `max_elements 1,000,000`, `cache_on_write_operations 1`, `enable_filesystem_query_cache_limit 0` | 44.96 GiB used (full), 10,798 segments, 4,792 keys | read cache for cold parts |

Policy `hot_cold`: volume `default` → `cold` (`blob_cached`), `move_factor 0.10`,
cold volume `prefer_not_to_merge=true`, `perform_ttl_move_on_insert=false`.

Server settings that matter: `max_server_memory_usage` 20 GB, `mark_cache_size`
2 GiB (1.41 GiB used), `index_mark_cache_size` 5 GiB (348 MiB used),
`uncompressed_cache_size` 8 GiB (unused: `use_uncompressed_cache=0`),
`background_pool_size` 16 × ratio 2 = 32 merge slots (on 4 cores),
`max_concurrent_queries` 1000, `concurrent_threads_soft_limit_ratio_to_cores` 2.
Profiles `default` (max_memory 4 GB, max_execution_time 600 s),
`st_interactive` (30 s, 40 M rows, 2 GiB read), `st_background` (300 s, 120 M
rows, 8 GiB, passive cache), `st_ai_sql` (readonly). **No user is bound to
`st_interactive`/`st_background`**; the app emits the lane as per-query
`SETTINGS` (`priority`, `max_threads`, cache mode, `max_execution_time`).

System log tables on the local disk: `query_log` 5.1 GiB (7 d), `part_log`
1.7 GiB (7 d), `processors_profile_log` 3.0 GiB / 167 M rows (3 d),
`trace_log` 0.6 GiB — ~10.7 GiB total.

### 2.3 Tables (active parts, 2026-09-16)

| table | engine | partition / order | rows | on disk | parts | cold | notes |
|---|---|---|---|---|---|---|---|
| `trades` | ReplacingMergeTree(block_time) | `toYYYYMMDD(block_time)` / `(slot, signature, event_index)`; TTL 60 d → cold; `idx_mint`, `idx_trader` bloom(0.01) G4 | 1,501 M | 237.8 GiB (413 GiB raw, 1.74×) | 1,620 (1,142 < 10 MiB) | 1,365 parts / 138.4 GiB | 482 partitions; **all meaningful data is 2026-06 onward** (partitions before that hold <40 k rows each) |
| `transfers` | ReplacingMergeTree | daily / `(mint, slot, signature, event_index)`; TTL 30 d → cold | 299 M | 30.1 GiB | 1,172 | 1,146 / 22.1 GiB | mint-first (good) |
| `candles_1s` | AggregatingMergeTree (MV from trades) | daily / `(mint, ts)`; TTL 30 d delete | 198 M | 12.8 GiB | 146 | – | |
| `trader_pnl_daily` | AggregatingMergeTree (MV) | monthly / `(mint, trader, day)`; TTL 90 d | 99 M | 7.0 GiB | 25 | – | |
| `holder_state` | ReplacingMergeTree(ver) | none / `(mint, owner)` | 48 M | 2.6 GiB | 7 | – | |
| `candles_1m` | AggregatingMergeTree (MV from candles_1s) | daily / `(mint, ts)`; TTL 365 d | 26 M | 1.8 GiB | 112 | – | |
| `mint_daily` | AggregatingMergeTree (MV from trades, `block_time >= 2026-08-07`) | monthly / `(mint, day)` | 5.3 M | 1.3 GiB | 35 | – | the counters/coverage rollup |
| `cohorts`, `coverage`, `creates`, `token_card`, `holder_book_meta`, `graduations`, `mint_price_summary`, `wallet_links`, … | Replacing/Aggregating | `tuple()` / mint-keyed | 0.1–3.4 M | ≤1.1 GiB each | 4–12 | – | point-lookup tables, all cheap |
| `trades_unpriced` | ReplacingMergeTree | daily / `(reason, mint, slot, …)`; TTL 30 d | 8.6 M | 835 MiB | 44 | – | |

Column weight in `trades`: `signature` 121.6 GiB (**51%**, compresses 1.02×
under default LZ4), `trader` 45.9 GiB (19%), `mint` 10.2 GiB (63 GiB raw —
would compress to near zero under a mint-first sort), every other column
≤10 GiB. Skip indexes: `idx_mint` 47 MiB, `idx_trader` 370 MiB.

Materialized views hanging off `trades`: `candles_1s_mv`, `mint_daily_mv`,
`trader_pnl_daily_mv`; off `candles_1s`: `candles_1m_mv`, `mint_price_summary_mv`.
Projection: only `creates.p_by_creator` (199 MiB). **`trades` has no projection.**

---

## 3. The data path as it actually runs

```mermaid
flowchart LR
  LS[Helius LaserStream gRPC] --> IDX[st-indexerd\nregistry + writer]
  IDX -- "INSERT every 1 s\n(216 rows avg, 19 tables)" --> T[(pulse.trades\nORDER BY slot…)]
  T -- MV --> C1[(candles_1s)] -- MV --> C1M[(candles_1m)]
  C1 -- MV --> MPS[(mint_price_summary)]
  T -- MV --> MD[(mint_daily)]
  T -- MV --> PNL[(trader_pnl_daily)]
  T -- "TTL 60 d, move_factor 0.10" --> BLOB[(Azure Blob ch-cold\nHot tier, 160 GiB)]
  BLOB -- "SLRU cache 45 GiB\non the SAME P20 SSD" --> CACHE[(blob_cached)]
  CACHE --> Q
  T --> Q{{queries}}
  Q -- "background lane\n192 k/day, 81 TiB" --> REC[reconcilers:\nrebuild_counters, coverage probe,\ncohort bundle scan, ATH seed,\npro-trader classifier]
  Q -- "interactive 329 k/day, 7 TiB" --> TERM[terminal: tape, candles,\nholders, traders]
  Q -- "unlaned 725 k/day, 5 TiB" --> API[st-api point lookups:\ncreates, coverage, graduations,\nholder_book_meta]
```

Where data is written, transformed, merged, moved, cached, read and dropped —
and whether each step still makes sense:

| step | what happens | still justified? |
|---|---|---|
| insert | writer flushes each table's `Inserter` every **1,000 ms** (`CH_WRITER_MAX_BATCH_AGE_MS` default) or 5,000 rows | **No.** Nothing reads ClickHouse within seconds of insert: the chart's live bar comes from the WS room, the candle ring's settle fence is 90 s, the freshness alert fires at 300 s. The 1 s timer exists from when the writer was 3 tables; it now drives 931 k parts/day. |
| MV fan-out | every trades insert fires 3 MVs, one of which fires 2 more → ~6 parts per flush | fine, but multiplied by the 1 s timer |
| merge | 527 k merges/day, 556 GiB written; single-partition Aggregating tables (`mint_price_summary`, `token_card`, `cohorts`) rewrite themselves hundreds of times a day | **Partly.** Merges are a function of parts; fix the parts. |
| TTL move | `trades` >60 d and `transfers` >30 d move to Blob; only 3 moves/day (1.35 GiB) now that the July bulk migration is done | yes — but see §5.4: reads are age-agnostic, so the age boundary does not reduce reads |
| cache | SLRU 45 GiB on the same SSD; background lane in passive mode (`read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1`) | yes — but every background miss is a Blob read *and* every hit is a local-disk read on a disk that has no IOPS left |
| read | mint-keyed scans see all 482 partitions | **No.** This is the defect. |
| drop | `candles_1s` 30 d, `trader_pnl_daily` 90 d, `candles_1m` 365 d, system logs 3–7 d; `trades`/`transfers` never dropped | yes |

---

## 4. Workload profile

### 4.1 Reads by lane (24h, `type='QueryFinish'`, SELECT only)

| lane (from `Settings['priority']`) | calls | qps | p50 | p95 | p99 | bytes read | Blob bytes | wall-hours |
|---|---|---|---|---|---|---|---|---|
| unlaned (st-api, priority 0) | 724,854 | 8.4 | 3 ms | 20 ms | 96 ms | 4.86 TiB | ~0 | 1.6 |
| interactive (priority 1) | 328,834 | 3.8 | 4 ms | 39 ms | 201 ms | 7.20 TiB | 68 MiB | 1.6 |
| **background (priority 10)** | 192,324 | 2.2 | 61 ms | 1.4 s | 11.2 s | **64.35 TiB** | **1.21 TiB** | **35.4** |
| failed (Code 159/241/307, all lanes) | 3,252 | – | 31 s avg | – | – | 16.84 TiB | **3.20 TiB** | 28.3 |

Interactive latency is healthy. The background lane consumes 93% of bytes and,
with the failures, 64 wall-hours of query time per day on a 4-core box — it is
running 2.7 queries' worth of wall clock at all times.

### 4.2 Top shapes by bytes (24h, finished only)

| # | shape (all `WHERE mint = ?` unless noted) | source | calls | bytes read | rows read | rows out | avg | p95 | Blob |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `count/countIf/sum(...)` over `LIMIT 1 BY signature,event_index` — `rebuild_counters` | trade_backfill.rs | 28,866 (+705 timeouts) | 21.07 TiB (+2.3) | 424 B | 28,866 | 977 ms | 1.6 s | 116 GiB (+292) |
| 2 | `min(slot), max(slot), count()` — coverage probe, 5 s deadline | trade_backfill.rs | 24,555 (+1,003 timeouts) | 18.83 TiB (+2.6) | 390 B | 24,555 | 711 ms | 1.3 s | 2.5 GiB |
| 3 | `groupUniqArray(trader) … GROUP BY slot HAVING uniqExact(signature) >= ?` — cohort bundle scan | cohort_backfill.rs | 14,015 (+1,288 timeouts) | 17.55 TiB (+11.4) | 302 B | 943,654 | 4.2 s | 22.7 s | **1,001 GiB (+2,900)** |
| 4 | `max(price_expr)` — ATH seed fallback | trade_backfill.rs | 3,273 | 2.82 TiB | 57 B | 3,273 | 2.3 s | 10.3 s | 66 GiB |
| 5/6 | per-trader sums for a mint (7 d window / unbounded) — top traders | terminal | 1,784 / 1,785 | 2.64 / 1.58 TiB | 32 / 10 B | 11 M each | 0.55 / 0.39 s | 0.9 / 1.1 s | – |
| 7 | `min(slot)` — cohort earliest-slot fallback | cohort_backfill.rs | 2,296 | 1.56 TiB | 32 B | 2,296 | 1.3 s | 5.6 s | 0.2 GiB |
| 8 | `max(high), min(ts) FROM candles_1s WHERE mint=?` — ATH candle read (`TERMINAL_ATH_SUMMARY_READ=0`) | trade_backfill.rs | 28,815 | 1.43 TiB | 30 B | 28,815 | 71 ms | 110 ms | – |
| 9 | `block_time, slot FROM creates WHERE mint=? LIMIT 1` | st-api | 248,748 | 875 GiB | 17.7 B | 7,679 | 4 ms | 8 ms | – |
| 10 | tape: 72 h of trades for a mint, `LIMIT 1 BY` | terminal | 1,390 | 848 GiB | 4.1 B | 248 k | 209 ms | 590 ms | – |
| 11 | multi-mint card refresh (`mint IN (...)`, 24 h vol) | terminal | 637 | 740 GiB | 9.7 B | 211 | 1.4 s | 4.7 s | – |
| 12 | `coverage WHERE mint=? ORDER BY updated_at DESC LIMIT 1` | st-api | 253,343 | 618 GiB | 12 B | 53,882 | 5 ms | 12 ms | – |
| 13 | `graduations WHERE mint=?` | st-api | 239,258 | 384 GiB | 7.8 B | 239 k | 3 ms | 6 ms | – |

Shapes 1–4 and 7 are the same defect wearing five hats. Shapes 9, 12, 13 are
cheap per call but scan 33–71 k rows for a point lookup on a `tuple()`-partitioned
`ORDER BY mint` table — that is normal (one granule per part × 6–10 parts) and not
worth optimising.

Bounded vs unbounded, all `trades` reads in 24h (finished + failed):

| kind | calls | bytes | rows | Blob | wall-hours |
|---|---|---|---|---|---|
| carries `slot >` / `block_time >` / partition predicate | 35,809 | 4.75 TiB | 49 B | 33 GiB | 1.8 |
| **unbounded `WHERE mint = ?`** | **78,239** | **81.11 TiB** | **1,424 B** | **4.38 TiB** | **60.7** |

### 4.3 Writes (24h, `system.part_log` + `query_log` INSERTs)

| table | INSERTs/day | avg rows/insert | p05 | new parts/day | NewPart bytes | MergeParts bytes | merge write amp |
|---|---|---|---|---|---|---|---|
| `trades` (+3 MVs) | 86,313 | 687 (trades 216) | 324 | 86,397 (+~4 MV parts each) | 3.57 GiB | 29.1 GiB | 8× |
| `trades_unpriced` | 97,688 | 14 | 2 | ~97 k | 0.35 GiB | 75.9 GiB | 222× |
| `token_card` | 66,813 | 5 | 1 | ~67 k | 0.11 GiB | 46.3 GiB | 420× |
| `shed_ranges` | 34,665 | 1 | 1 | ~35 k | 1.3 MiB | 4.1 GiB | 3,100× |
| `creates` | 31,844 | 5 | 1 | ~32 k | 36 MiB | 21.5 GiB | 600× |
| `dex_checked` / `fee_claims` / `cohorts` / `coverage` / `wallet_links` / `holder_book_meta` / `slot_expected` | 16–24 k each | 1–28 | 1 | ~150 k total | <200 MiB | 9–28 GiB each | 100–10,000× |
| `mint_price_summary` (MV of MV) | – | – | – | 66,285 merges | – | 74.5 GiB | table is 85 MiB → rewritten ~900×/day |
| `candles_1m` (MV of MV) | – | – | – | 46,027 merges | – | 59.4 GiB | 1.8 GiB table |
| **total** | **~450 k INSERT/day** | | | **931,341 NewPart/day (10.8/s)** | **13.5 GiB** | **556 GiB (6.6 MiB/s)** | **41×** |

`RemovePart` 1.46 M/day. Failed inserts: 2/day (Code 252, old-partition lane).
`DelayedInserts` 0, `PartsActive` 5,218 / `PartsOutdated` 8,347 (`old_parts_lifetime` 480 s).
The `ClickHouseLowInsertBatchRows` alert (`InsertedRows/InsertQuery < 1000`)
has been firing continuously; at the current mix its average is ~30 rows/insert
and it cannot clear even if `trades` alone batched at 5,000, because 14 tables
insert 1–28 rows on the same timer.

### 4.4 Blob and cache

| metric | 24h | 7d avg/day | since restart (21.2 d) |
|---|---|---|---|
| `AzureGetObject` | 3.31 M | 2.82 M | 38.8 M |
| bytes read from Azure | 4.36 TiB | – | 48.4 TiB |
| `AzureUpload` / `StageBlock` / `CommitBlockList` / `DeleteObjects` | 81 / ~0 / ~0 / 0 | – | 689 / 299 / 20 / 1 |
| bytes served from the SLRU cache | 11.47 TiB | – | 206.7 TiB |
| cache byte hit rate | 72.4% | 70.7% | 81% |
| cache request hit rate | – | – | 98% (3.67 B hits / 74.8 M misses) |

Read:write on Blob ≈ 41,000:1. Writes are the daily TTL move (2–5 parts).
Blob reads are rising: 24h is +17% vs 7d, 7d is +54% vs the 21-day average.

### 4.5 Local disk

| metric (device `sdb`, 7d) | value | P20 limit |
|---|---|---|
| read IOPS avg / p95 (read+write) | 1,961 / 3,780 | 2,300 (burst 3,500) |
| write IOPS avg | 38 | |
| throughput avg (r+w) | 145 MiB/s | 150 MB/s |
| busy (`io_time`) | 63% | |

**INFERENCE.** 11.47 TiB/day of cache reads = 139 MiB/s, which is the disk's
entire measured throughput. The local SSD is a read-back device for the blob
cache; the page cache (23.7 GiB) cannot hold a 45 GiB cache plus 99 GiB of hot
`trades` plus 40 GiB of other tables. Query wall time in the background lane is
disk queueing, not CPU (iowait 6%, CPU 34%).

### 4.6 Hourly profile (yesterday)

Query rate 10–20 qps, bytes 2.1–4.6 TiB/h, Blob reads 17–107 GiB/h; the Blob
peak (15:00–18:00 and 22:00–23:00 UTC) tracks the cohort bundle scan, not user
traffic.

---

## 5. Storage analysis

### 5.1 Where the 503 GiB goes (FACT)

| | GiB |
|---|---|
| hot parts, all tables (`default` disk, active) | 147.1 |
| blob cache (`blob_cached`) | 45.0 |
| system log tables | 10.7 |
| outdated parts awaiting removal, tmp, metadata, filesystem overhead | ~-5 (used 197.4 total) |
| **free** | **306.2** |

Net growth −4.3 GiB/day of free space (7d `deriv`): predicted 176 GiB free in
30 days, 80% used mid-November, full ~2026-11-26. Trades alone adds ~2.8 GiB/day
on disk (Sept: 44.5 GiB / 16 d).

### 5.2 Is the free space "unused"? (INFERENCE)

Free space is not the constraint; **IOPS is**. Filling the disk with a bigger
cache or a longer hot window adds nothing when the device is at its IOPS cap
serving false-positive granules. The correct order is: remove the reads
(Phase 1+2), *then* revisit `blob_cached.max_size` and the 60 d boundary with a
disk that has headroom. The doc's own invariant still holds: the cache lives on
the same disk as the hot parts and `move_factor` evaluates instantaneous free
space, so cache growth must never push free space under 0.10 × 503 = 50 GiB.
Required operational headroom today: ~50 GiB (move_factor line) + one day of
merge/tmp spill (≤10 GiB) + one restart's cache refill burst — call it 70 GiB.
Everything above that (≈236 GiB) is available for growth, not needed for
caching.

### 5.3 Cache assessment

| question | answer |
|---|---|
| type / size / policy | filesystem cache over the blob disk, 45 GiB (`max_size`), SLRU 70/30, max 1 M elements (10,798 in use) |
| full? | yes, 44.96 / 45 GiB; 4,792 distinct remote files; 10,394 of 10,798 segments have ≥1 hit |
| effectiveness | 72% of bytes and 98% of requests are hits **under a workload designed to defeat it** (one-pass scans of 226 parts per query) |
| what is in it | cannot be listed per table on 24.8 through the read-only proxy (`system.remote_data_paths` join timed out); by construction it is `trades` cold parts, since `transfers` cold reads are ~6 GiB/day |
| after restart | rescanned from disk (`load_metadata_threads 8`), then a refill burst (documented in the manifest) |
| during merges | cold volume has `prefer_not_to_merge`, so merges never touch it |
| working set | the scans have **no working set**: each query touches ~226 parts spread over 2 years. The "hot set" the cache protects is whatever 45 GiB of the 138 GiB cold tier the SLRU has promoted. A bigger cache would raise the byte hit rate roughly linearly (138 GiB would make it ~100%) — but would still burn the same local IOPS. |

**RECOMMENDATION.** Do not resize the cache now. After Phase 2, cold reads
become `(mint, slot)` range reads of a few granules; the cache's job becomes
"hold the cold granules of mints users still open", which is a working set
measured in GiB. Re-measure then; 45 GiB will likely be more than enough.

### 5.4 Tiering vs access age (OBSERVATION, 6h window, all `trades` queries, partitions actually read)

| partition age | partition-reads | share |
|---|---|---|
| 0–1 d | 33,765 | 2% |
| 2–7 d | 96,169 | 7% |
| 8–30 d | 361,870 | 25% |
| 31–60 d (hot) | 453,250 | 31% |
| 61–180 d (cold) | 471,679 | 32% |
| >180 d (cold) | 39,775 | 3% |

Reads are **age-uniform** (they follow where the rows are, not how old they
are), because no query says "when". A hot/cold boundary by age can therefore
not reduce reads; it only decides which device the false positives are read
from. The 60 d boundary is right *for the data* (p99 mint lifetime is 51 days,
p90 is 3 days, p50 is 0 days — measured on 3.2 M mints) and will become right
*for the reads* only once reads are mint-clustered (Phase 2).

### 5.5 Cold part fragmentation

`trades` cold: 1,365 parts, 1,142 of them <10 MiB; partition 20260731 has 293
parts (3.35 KiB … 683 MiB), 20260810 has 107. `prefer_not_to_merge` freezes them
forever. Today each cold part costs one bloom-index read per query (cached) and
one `GetObject` per column file touched. After Phase 2 those parts are rebuilt
compacted as a side effect; no separate compaction pass is needed.

### 5.6 Blob cost (INFERENCE from list prices; the account is Hot LRS)

| item | today | after Phase 2 |
|---|---|---|
| storage 160 GiB × $0.018 | $3/mo | $3/mo (→ smaller: mint-sorted `mint`/`trader` compress far better) |
| GET 3.3 M/day × $0.0044/10k | ~$44/mo | <$1/mo |
| PUT (TTL moves) | <$0.10/mo | same |
| retrieval / egress (Hot, same region) | $0 | $0 |

Azure "Storage" service spend is $248.90 MTD (~$480/mo) for the whole
subscription — dominated by managed disks, not by this account. **The Blob
bill is not the problem; the SSD time and the timeouts are.**

---

## 6. Query analysis: the mechanism, proven

### 6.1 EXPLAIN evidence (FACT)

`SELECT count() FROM pulse.trades WHERE mint = '3URp…pair'` (31,209 trades,
born 2026-09-05, 11 days old):

| index stage | parts | granules |
|---|---|---|
| MinMax / Partition / PrimaryKey | 1617/1617 | 190,974/190,974 |
| Skip `idx_mint` bloom G4 | **226/1617** | **10,649/190,974 (≈87 M rows)** |

Same query + `AND slot >= 444426061` (its create slot):

| stage | parts | granules |
|---|---|---|
| PrimaryKey `slot ∈ [create, +∞)` | 119/1619 | 27,036 |
| Skip `idx_mint` | 66/119 | **9,282** |

Ran in **2,990 ms** reading ~76 M rows to count 31,209 → **2,400× row
amplification even when bounded**. A 130-trade mint (`9ZME…moon`, 66 days old):
2,269 granules unbounded → 1,945 bounded. The bound removes parts, not
granules: all real data is June-2026-onward, so most rows post-date any mint's
birth, and the bloom filter selects ~1% of everything in range regardless.

### 6.2 Why the bloom filter cannot fix this (INFERENCE, arithmetic)

1.5 B rows / (8,192 × 4) = 45,800 bloom blocks; 1% FPR → ~458 false blocks ×
32,768 rows ≈ **15 M rows/query of guaranteed waste**, on top of every true
block being read whole (8,192 rows) for the 1–3 rows that belong to the mint.
Observed: 14.9 M rows/call for shape 1 and 22.7 M for shape 3 — consistent.
Lowering FPR to 0.001 and granularity to 1 would cut the floor ~40× but not the
true-block amplification, and needs a `MATERIALIZE INDEX` mutation over the
cold tier. It is the fallback if Phase 2 is refused, not the fix.

### 6.3 Negative lookups (OBSERVATION, 90 min sample joined to `mint_daily`)

| shape | mints probed | with 0 trades now | median trades |
|---|---|---|---|
| coverage probe (2) | 1,135 | 14.7% | 14 |
| bundle scan (3) | 417 | 0% | 140 |
| rebuild_counters (1) | 1,914 | 0% | 35 |

So these are mostly real, small mints (median 14–140 trades) each costing a
15–22 M-row scan: 100,000–1,000,000 rows read per row returned.

### 6.4 Why rebuild_counters does not use the rollup (FACT)

`mint_daily::counters()` requires `Tier::CountersAndFees` = `history_complete &&
fees_current`. `fees_current = baked_cutover >= FEE_MODEL_MIN_CUTOVER (20260814)
&& stale_ledger_days == 0`. Prod: baked cutover **2026-08-07** (MV DDL `WHERE
block_time >= '2026-08-07'`), stale ledger days **15** (seeded 2026-08-11…13,
before `FEE_MODEL_EPOCH_UTC` 2026-08-13 08:33:28). Gauges:
`gate_open=1`, `worst_fold_ratio=100`, `drifted/unfolded/inflated=0`,
**`fee_model_current=0`**. The counters tier can never open with the current
cutover; the History tier (min/max slot, first/last sig) is open and *is* being
used (44,302 rollup coverage reads/day at 17 ms).

### 6.5 Abandoned work (FACT)

`cancel_http_readonly_queries_on_client_close = 0` (default). The client
(`clickhouse-rs` over HTTP) gives up at 5–15 s (`POINT_PROBE_MAX_SECS`,
`REBUILD_WALL_BUDGET`); the server runs on to its 60 s `max_execution_time` and
then throws Code 159. Setting the flag to 1 per query is accepted by this server
(verified: `SELECT 1 SETTINGS cancel_http_readonly_queries_on_client_close=1`).
3,105 such queries/day read 16.7 TiB and 3.19 TiB from Blob.

### 6.6 Other error classes (24h)

Code 307 `TOO_MANY_BYTES` (1 GiB cap) 77; Code 241 memory (3.73 GiB on the
bundle scan) 70; Code 252 too-many-partitions 2. Lifetime counters since
restart: TIMEOUT 43,931, TOO_MANY_BYTES 22,290, TOO_MANY_ROWS 17,007, MEMORY
1,903. The `ClickHouseQueryTimeouts` alert threshold (>50 / 15 m) sits just
above the steady rate (~32 / 15 m), so a permanent 3,100/day failure rate has
never paged.

---

## 7. Root causes vs symptoms

| root cause | symptoms it produces |
|---|---|
| **R1. `trades` sort key serves the writer's one-off catch-up, not the readers.** `mint` is not a sort-key prefix; the bloom filter can skip but cannot cluster. | 81 TiB/day unbounded scans; 15–22 M rows per one-row answer; 226 parts touched per query; age-uniform reads defeating tiering; 3,105 timeouts/day; 70 OOMs/day; SSD IOPS saturation; 4.4 TiB/day Blob reads; cache churn; p99 11 s in the background lane |
| **R2. The rollup gate for counters is closed by construction** (cutover 08-07 < fee-model floor 08-14; 15 pre-epoch ledger days). | shape 1 (23 TiB/day) runs at all; the largest share of the timeouts' Blob bytes |
| **R3. Migration 0036 never ran; `TERMINAL_ATH_SUMMARY_READ` never flipped (0038 backfill never verified: `mint_price_summary.first_ts` starts 2026-08-08, i.e. no history backfill).** | shapes 2, 4, 7, 8 (24 TiB/day) run against `trades`/`candles_1s` instead of two 4 GiB / 86 MiB structures |
| **R4. Abandoned HTTP queries are not cancelled server-side.** | 16.7 TiB/day (3.2 TiB Blob) read for results nobody receives |
| **R5. 1-second flush timer on 19 inserters** (default `CH_WRITER_MAX_BATCH_AGE_MS=1000`). | 931 k parts/day, 527 k merges/day, 556 GiB/day merge writes, permanent `LowInsertBatchRows`, and 6.6 MiB/s of write contention on a saturated disk |
| **R6. The cohort bundle scan is whole-history by design** (`"any block"`), unfloored even when the create slot is known. | shape 3: 1 TiB/day Blob on success + 2.9 TiB on timeouts, the largest Blob reader and the OOM source |

Not root causes (checked and cleared): cache size, cache policy, memory limits,
node CPU, merge pool sizing, TTL boundaries, partitioning granularity (daily is
right for 20 M rows/day and TTL-by-partition), Blob tier, network path,
dashboards/polling (st-api point lookups are 4 ms), retries (queue backoff is
exponential and observed working: coverage probe failures back off up to 2 h).

---

## 8. Architecture options

| option | what changes | expected reads | Blob | SSD busy | latency | cost | complexity / risk | rollback |
|---|---|---|---|---|---|---|---|---|
| **A. App + env only** (Phase 1): rollup counters without fees, cancel-on-close, slot-floored bundle scan, 5 s flush, fee-gate repair, ATH summary flip | code + 4 env vars + 1 MV ALTER + 2 one-shot backfills | 93 → ~35 TiB/day | 4.4 → ~1 TiB/day | ~63% → ~35% | timeouts → <300/day | $0 | low; every piece is a documented switch or a pure SQL builder change with pinned tests | env revert / redeploy |
| **B. Bloom retune** (`bloom_filter(0.001) GRANULARITY 1` on `mint`) | `DROP/ADD/MATERIALIZE INDEX` mutation over 1,620 parts (reads `mint` column: 10 GiB, 8 GiB of it from Blob) | −40% of remaining scan rows (kills the FP floor only) | −40% | −30% | – | one-off hours of I/O | medium: mutation on a saturated disk; index grows ~6× (47 → ~300 MiB) | drop index |
| **C. Narrow projection `(mint, slot)`** (migration 0036 as written) | `ADD PROJECTION` + `MATERIALIZE PROJECTION` mutation; `deduplicate_merge_projection_mode='rebuild'` on every merge | fixes shapes 2 and 7 only (~20 TiB); nothing for 1, 3, 4, 5, 6, 10, 11 | partial | partial | – | +3.8 GiB | medium; projection rebuild on 18.7 k merges/day; still leaves the sort key wrong | drop projection |
| **D. Re-sort `trades` to `ORDER BY (mint, slot, signature, event_index)`** (Phase 2) | new table + `INSERT SELECT` per partition + `EXCHANGE TABLES` + delta via `ATTACH PARTITION FROM`; drop `idx_mint`; keep daily partitions, TTL, MVs, `idx_trader` | every mint shape reads its own granules: 22 M → ~10–50 k rows/query (≈2,000×); remaining bytes ≈ interactive + trader-keyed ≈ 5–8 TiB/day | → ~0.1 TiB/day | → <20% | background p99 11 s → <1 s; timeouts → 0 | one change window (est. 3–6 h of copy at 20–100 MiB/s); +~150 GiB transient local disk (306 free) | **medium-high**: a 238 GiB rewrite on a live single node; needs the writer/MV swap sequence in §11 exactly; ReplacingMergeTree dedup key changes from a 3-tuple to a 4-tuple that is functionally identical (`signature+event_index` determine `mint`) | keep the old table attached as `trades_old` until validated; `EXCHANGE` back is one statement |
| **E. Full projection `(mint, slot, …all columns)`** | same rewrite cost as D, doubles storage (~240 GiB), rebuild-on-merge forever | same as D | same | same | 2× storage, 2× merge writes | worse than D in every dimension | drop projection |
| **F. Bigger disk/node** (P30, E8) | money | none (the scans grow with data) | none | delays saturation ~2× | – | +$130–250/mo | zero risk, zero fix | – |

**Quantitative comparison (what each leaves on the table per day):** A alone
leaves ~35 TiB/day of mint scans (shapes 2–7, 10, 11 minus the rollup wins);
A+B ~20 TiB; A+C ~15 TiB; **A+D ~5–8 TiB, all of it useful reads**. E is D at
twice the cost; F is not a solution.

**Challenge to D (things that could make it fail):**
1. *The catch-up query* `WHERE slot > ? ORDER BY slot LIMIT 1 BY …` loses its
   PK range. Mitigation: parts are still slot-contiguous (each flush is ~5 s of
   chain time) and partitions are daily, so the part-level `minmax` on the
   partition key plus an added `INDEX idx_slot slot TYPE minmax GRANULARITY 1`
   bound it to the newest parts. It runs once per restart; even a full-day
   partition scan (30 M rows) is a few seconds. Verify with `EXPLAIN` on the
   new table before the swap.
2. *MV dependencies follow the name or the UUID?* In an Atomic database
   `EXCHANGE TABLES` re-points name→UUID; view dependencies are registered by
   `StorageID` (name) and `DatabaseAtomic::renameTable(exchange=true)` calls
   `DatabaseCatalog::updateDependencies` for both sides. **Must be verified
   empirically** on a scratch table + scratch MV in prod (§11 step 0) before
   the real swap — if the MVs stayed on the old UUID, candles would silently
   stop folding.
3. *Duplicate rows across the copy/delta boundary* are collapsed by
   ReplacingMergeTree; `LIMIT 1 BY` readers are exact before the merge, and the
   `count()`-only readers (coverage) tolerate over-count until merge exactly as
   they do today with replays.
4. *Disk during the copy*: cold partitions are copied to local first
   (`perform_ttl_move_on_insert=false`) then moved; do it partition-by-partition
   with `ALTER TABLE … MOVE PARTITION … TO VOLUME 'cold'` after each old
   partition so local usage never exceeds ~+60 GiB.
5. *The copy competes with production on a saturated disk*. That is why
   Phase 1 goes first: with the scans gone, the disk has 100+ MiB/s to spare.
6. *`trades` DDL is "boot-applied" in places* (`ensure_schema` applies 0031/0039
   MV DDL at boot, and 0040 sets the hot TTL). The new table must carry the
   identical column set, TTL, settings and indexes minus `idx_mint`; the
   `ensure_schema` path must be checked for any `ORDER BY` assertion.

**Recommended:** A now, D as the architecture; B only if D is refused; C is
superseded by D.

---

## 9. Recommended architecture

```mermaid
flowchart LR
  IDX[st-indexerd writer\nflush every 5 s] --> T[(pulse.trades\nORDER BY mint, slot, signature, event_index\nPARTITION BY day, TTL 60 d → cold\nidx_trader bloom, idx_slot minmax)]
  T -- MV --> C1[(candles_1s)] --> MPS[(mint_price_summary)]
  T -- MV --> MD[(mint_daily\ncounters tier OPEN)]
  T -- TTL --> BLOB[(Blob Hot\ncold granules of dead mints)]
  BLOB --> CACHE[(SLRU 45 GiB\nholds the cold granules\nof mints still opened)]
  REC[reconcilers] -- "rollup first;\ntrades reads are (mint,slot) ranges;\ncancel on client close" --> T
  TERM[terminal + st-api] --> T
```

Placement rules after the change:
- Hot SSD holds the last 60 d of `trades` (~100 GiB), all rollups and point tables (~30 GiB), the cache (45 GiB), logs (≤10 GiB): ~185 GiB, 320 GiB free → 2 years of growth at 2.8 GiB/day before the P20 is 80% full.
- Blob holds >60 d `trades` and >30 d `transfers`; reads to it are range reads of a few granules for old mints somebody re-opens; the cache's protected segment holds exactly those.
- Every background reader asks the rollup first and the base table second; the base-table read is a sort-key range; the server cancels it when the caller stops waiting.

---

## 10. SLOs and engineering targets (with reasons)

| target | value | why this number |
|---|---|---|
| background-lane p99 | < 1.5 s (today 11.2 s) | the 5 s `POINT_PROBE_MAX_SECS` budget must succeed at p99, not p50 |
| Code 159 timeouts | < 50/day (today 3,105) | below the existing alert's 15 m threshold with margin, so the alert becomes meaningful |
| unbounded `trades` scans | 0/day | after D every mint scan is a range; the alert in §14 pins it |
| rows read per row returned, shapes 1–4 | < 1,000 (today 10⁵–10⁶) | one granule (8,192) per matched range plus one for the boundary |
| Blob GET/day | < 200 k (today 3.3 M) | cold reads only for re-opened old mints; keeps Blob ops under $3/mo |
| SSD busy | < 25% (today 63%) | leaves 3× headroom for a restart refill burst or a backfill |
| parts created/day | < 200 k (today 931 k) | 5 s flush → ~190 k; merges scale with it |
| local disk | ≥ 100 GiB free at all times | move_factor line (50 GiB) + one restart refill (45 GiB) + margin |
| cache byte hit rate | > 90% (today 72%) | once reads have a working set, misses should be first-touch only |
| recovery | pod restart < 10 min (startupProbe budget, unchanged) | fewer parts (cold compaction as a side effect of D) makes boot faster, not slower |

---

## 11. Implementation plan (ordered; each entry: current → change → reason → impact → risk → validation → rollback)

### Phase 1 — app and env, no data surgery (PR into `dev`, staging soak, promote)

**1.1 Serve counters from the rollup without the fee leg** — `crates/st-indexer/src/mint_daily.rs`, `trade_backfill.rs`
- current: `counters()` needs `fees_current`, which is 0 → 28.9 k full scans/day
- change: add `counters_without_fees()` on `Tier::History`; `rebuild_counters` uses it when `counters()` returns `None`, applies tx/buy/sell/vol with `fees = 0` (the apply is raise-only, so a zero fee is a no-op) and **skips** the downward fee correction until fees are current
- reason: the doc's own two-tier design says only `fees_lamports` depends on the fee model; the History tier is machine-checked complete (`gate_open=1`, fold 100%)
- impact: −21 TiB/day reads, −116 GiB/day Blob, −705 timeouts/day; fee correction pauses until 1.5 lands (today it runs from a scan that times out 2.4% of the time)
- risk: a mint with rows only in unfolded pre-cutover days would get counters from the rollup instead of the scan — impossible while `gate_open=1` (the gate is global and fails closed on any unledgered day)
- validation: shape 1 disappears from `query_log`; `st_indexer_mint_daily_*` unchanged; card tx counts unchanged on a sample of 20 mints
- rollback: revert the PR (no state)

**1.2 Cancel abandoned queries server-side** — `trade_backfill.rs::lane_settings`
- current: `cancel_http_readonly_queries_on_client_close` default 0
- change: emit `cancel_http_readonly_queries_on_client_close = 1` on both lanes
- reason: verified accepted per-query on 24.8.14.39; the client already gives up at 5–15 s
- impact: −12 TiB/day reads, −2.4 TiB/day Blob (the 60 s tail of every abandoned query)
- risk: none for correctness (the client had already discarded the result); the server frees the slot earlier
- validation: Code 159 count falls; `ExceptionWhileProcessing` avg duration falls from 31 s to ≤15 s
- rollback: revert

**1.3 Floor the bundle scan at the anchored create slot** — `cohort_backfill.rs::ch_bundle_blocks_sql`
- current: whole-history `WHERE mint = ? AND side='buy'`
- change: `AND slot >= ?` bound to `create_slot` when the cohort is anchored on a `pulse.creates` row (chain truth: no buy precedes the create instruction); unanchored stays unfloored
- reason: semantics-preserving; converts the PK stage from 1617 parts to the mint's lifetime
- impact: modest on bytes (§6.1) but large on *parts*: 226 → ~66, i.e. −70% of the `GetObject` calls of the largest Blob reader; bigger after D
- risk: none when anchored (the same floor the scheduling coverage probe already uses)
- validation: shape 3 `AzureGetObject` per call drops; `bundlers` sets unchanged on a sample
- rollback: revert

**1.4 Flush every 5 s** — `k8s/frankfurt/apps/st-indexerd.yaml`: `CH_WRITER_MAX_BATCH_AGE_MS=5000`
- current: 1,000 ms default → 931 k parts/day
- change: 5,000 ms (clamp allows 50…10,000)
- reason: nothing reads within 5 s of insert (candle ring settle fence 90 s; live bar from WS; freshness alert 300 s); trades batches become ~1,100 rows
- impact: parts −80%, merges −80% (−450 GiB/day of merge writes), `mint_price_summary`/`token_card` rewrite storms −80%
- risk: a crash loses up to 5 s instead of 1 s of un-flushed rows — already covered by the gap healer / persist frontier; restart-catch-up window unchanged
- validation: `ClickHouseProfileEvents_InsertedCompactParts+InsertedWideParts` rate −80%; `MergeParts` bytes/day −80%; `st_indexer_ch_last_insert_timestamp_seconds` lag ≤ 6 s
- rollback: env revert + rollout

**1.5 Repair the fee gate (ops runbook, one-time, off-peak)**
- current: `fee_model_current=0` (cutover 08-07 < 08-14; 15 pre-epoch ledger days)
- change: (a) `ALTER TABLE pulse.mint_daily_mv MODIFY QUERY … WHERE block_time >= '2026-08-14'` + `CH_MINT_DAILY_CUTOVER=2026-08-14`; (b) `CH_MINT_DAILY_BACKFILL=1` for one boot so 08-07…08-13 are re-seeded from `trades FINAL` (7 days); (c) `CH_MINT_DAILY_REBUILD_DAYS=<the 15 days with done_at < 2026-08-13 08:33:28>` for one boot; (d) unset both
- reason: restores the intended design; fee correction resumes
- impact: `fee_model_current` → 1; 1.1's fallback becomes unnecessary
- risk: the gate closes globally while any day is unledgered (documented); each day's reseed is a `trades FINAL` scan of one partition (~4 GiB) — run one day at a time, off-peak, after 1.1–1.4 so the raw-scan storm it triggers is small
- validation: `st_indexer_mint_daily_fee_model_current=1`, `stale_fee_model_days_sql()` = 0, `worst_fold_ratio` stays 100
- rollback: the ledger + rows are rebuilt deterministically; `CH_MINT_DAILY_READ=0` for the duration is the documented fail-safe

**1.6 ATH summary flip (ops, one-time)**
- current: `TERMINAL_ATH_SUMMARY_READ=0`; `mint_price_summary` folds live only since 2026-08-08; 28.8 k unbounded `candles_1s` reads/day + 3.3 k `trades` max-price scans
- change: run the 0038 backfill (`INSERT INTO pulse.mint_price_summary SELECT mint, max(high), min(ts), max(ts) FROM pulse.candles_1s GROUP BY mint` — candles only hold 30 d, so this is the maximum recoverable history), run the header's verification query, then set the env to `1`
- impact: −1.4 TiB/day (`candles_1s`) and, for mints born after 08-08, −2.8 TiB/day (`trades` max-price)
- risk: an un-backfilled mint reports a too-low ATH — the existing `candle_covers_lifetime` guard falls back to the trades scan for exactly those, so the risk is cost, not correctness
- rollback: env revert

**1.7 Alerts** — `k8s/frankfurt/monitoring/monitoring-alerts.yaml` (§14)

### Phase 2 — re-sort `pulse.trades` (change window, hand-run, after Phase 1 has soaked ≥3 days)

Recorded as `migrations/clickhouse/0048_trades_mint_ordered.sql` (a record,
not a boot migration — same handling as 0028/0036). Steps:

0. **Verify the swap mechanics on scratch objects in prod** (5 min): create
   `pulse._swap_probe_a`/`_b` and a `TO` MV on `_a`; insert into `_a`, `EXCHANGE
   TABLES _a AND _b`, insert into `_a` again, confirm the MV target received
   the second insert. Drop all three. If it fails, the swap is `DETACH`
   MVs → `EXCHANGE` → `ATTACH` MVs, with a ≤10 s writer pause.
1. `CREATE TABLE pulse.trades_v2 … ORDER BY (mint, slot, signature, event_index)`
   — identical columns/codecs/TTL/settings/`idx_trader`, plus `INDEX idx_slot
   slot TYPE minmax GRANULARITY 1`, no `idx_mint`.
2. `SYSTEM STOP MOVES pulse.trades_v2`. For each partition oldest→newest
   except today: `INSERT INTO trades_v2 SELECT * FROM trades WHERE _partition_id
   = 'YYYYMMDD' SETTINGS max_threads=2, max_insert_threads=2,
   max_execution_speed_bytes=…`, then for partitions older than 60 d `ALTER
   TABLE trades_v2 MOVE PARTITION 'YYYYMMDD' TO VOLUME 'cold'`. Log rows in vs
   out per partition (dedup shrinks cold partitions ~0.06%, measured in
   §12.5 of the tiering doc).
3. Copy today's and yesterday's partitions last; record `X = max(slot)` copied.
4. `EXCHANGE TABLES pulse.trades AND pulse.trades_v2` (now `trades` is
   mint-ordered; live inserts + MVs continue on the name).
5. Delta: `INSERT INTO pulse._trades_delta SELECT * FROM pulse.trades_v2
   WHERE slot > X` (`_trades_delta` = same DDL, no MVs) then `ALTER TABLE
   pulse.trades ATTACH PARTITION 'today' FROM pulse._trades_delta` — MVs are
   not fired by `ATTACH PARTITION FROM`, so candles are not double-folded.
6. `SYSTEM START MOVES`; `EXPLAIN indexes=1` on the four shapes; confirm
   `stream_trades_after` plan bounds to today's parts; keep `trades_v2` (the
   old table) attached for 7 days; then `DROP` it.
7. Follow-up PR: update the writer's module doc (the "`slot` leads the key"
   comment), 0036/0037 headers, `clickhouse-tiering.md`.

Rollback at any step before 6: `DROP TABLE trades_v2`. After 4: `EXCHANGE`
back (one statement; the delta rows are also in the old table because the
writer wrote them there before the swap).

---

## 12. Validation plan (baseline captured 2026-09-16, re-measure 24h after each phase)

| metric | baseline | after Phase 1 (expected) | after Phase 2 (expected) | source |
|---|---|---|---|---|
| bytes read/day (SELECT, finished) | 76.5 TiB | ~30 | ~6 | `query_log` |
| bytes read/day (failed) | 16.8 TiB | <2 | ~0 | `query_log` |
| Blob GET/day | 3.31 M | ~1 M | <0.2 M | `AzureGetObject` |
| Blob bytes/day | 4.36 TiB | ~1 | <0.1 | `ReadBufferFromAzureBytes` |
| Code 159/day | 3,105 | <300 | <50 | `query_log` / `ErrorMetric_TIMEOUT_EXCEEDED` |
| background p50 / p95 / p99 | 61 ms / 1.4 s / 11.2 s | 40 / 800 / 5,000 | 10 / 100 / 800 | `query_log` |
| interactive p99 | 201 ms | ≤201 | ≤150 | `query_log` |
| shape 1 calls/day on `trades` | 28,866 | 0 | 0 | `query_log` |
| rows read per call, shape 3 | 21.6 M | ~15 M | <50 k | `query_log` |
| NewPart/day | 931 k | ~190 k | ~190 k | `part_log` |
| MergeParts bytes/day | 556 GiB | ~110 | ~110 | `part_log` |
| sdb read IOPS avg / busy | 1,961 / 63% | ~1,000 / 35% | <400 / <20% | node-exporter |
| cache byte hit rate | 72% | ~80% | >90% | ProfileEvents |
| `DiskAvailable_default` | 306 GiB | ≥300 | ≥250 during copy, ≥300 after | asynchronous_metrics |
| CH CPU avg | 1.36 cores | ~1.0 | ~0.6 | cAdvisor |
| `fee_model_current` | 0 | 1 | 1 | st-indexerd |
| `trades` cold parts | 1,365 (1,142 tiny) | same | ~150 | `system.parts` |

Success is the table above, not "the config changed".

---

## 13. Capacity model

Inputs (OBSERVATION): trades 18–21 M rows/day, ~2.8 GiB/day on disk; other
tables ~1.5 GiB/day; Blob +1–2 GiB/day (TTL moves); queries +~5%/month
(background lane volume follows visible-token count, not data size).

| horizon | rows | local disk used (today's arch) | local disk used (after D) | Blob | reads/day (today's arch) | reads/day (after D) | first thing to fail |
|---|---|---|---|---|---|---|---|
| now | 1.50 B | 197 GiB | ~185 GiB (cache + logs + 60 d + rollups) | 160 GiB | 93 TiB | ~6 TiB | **SSD IOPS (already)** |
| +30 d | 2.1 B | 327 GiB | ~190 GiB | 220 GiB | 125 TiB (scan cost grows with rows) | 6.5 TiB | timeouts > 5 k/day; interactive p99 degrades |
| +90 d | 3.3 B | full (~2026-11-26) | ~200 GiB | 340 GiB | 190 TiB | 7 TiB | disk full (today's arch) |
| +180 d | 5.1 B | – | ~215 GiB | 520 GiB | – | 8 TiB | Blob GET cost still <$5/mo; `idx_trader` scans (pro-trader, wallet trades) become the largest reader → next optimisation is `trader`-keyed |
| +365 d | 8.7 B | – | ~250 GiB | 880 GiB (~$16/mo) | – | 10 TiB | P20 at 50%; node CPU ~1.5 cores; single-node write path fine (216 rows/s → 400) |

With today's architecture the disk fills in ~70 days and the scan cost grows
linearly with rows, so the timeout rate roughly doubles by December. After D
the system is data-size-insensitive for mint-keyed reads; the next bottleneck
(≈6 months) is the `trader`-keyed shapes, which want either a `(trader, slot)`
projection or the `trader_pnl_daily` rollup being used on the request path.

---

## 14. Monitoring plan

Add / change in `monitoring-alerts.yaml` (rule names as they will land):

| rule | expr (sketch) | why |
|---|---|---|
| `ClickHouseBlobReadRateHigh` | `sum(rate(ClickHouseProfileEvents_ReadBufferFromAzureBytes[1h])) > 20 MiB/s for 30m` | today 53 MiB/s; the regression signal for R1/R6 |
| `ClickHouseBlobGetObjectRateHigh` | `rate(AzureGetObject[1h]) > 10/s` | today 38/s |
| `ClickHouseDiskSaturated` | `rate(node_disk_io_time_seconds_total{device="sdb"}[10m]) > 0.5 for 30m` on the CH node | the actual bottleneck had no alert |
| `ClickHousePartsCreatedRateHigh` | `rate(ClickHouseProfileEvents_InsertedCompactParts + InsertedWideParts[15m]) > 4/s` | replaces `LowInsertBatchRows` as the parts-bomb early warning (that rule cannot clear with 14 low-volume timers) |
| `ClickHouseLowInsertBatchRows` | keep, threshold → 200 rows | honest for the current table mix |
| `ClickHouseQueryTimeoutsSteady` | `increase(ErrorMetric_TIMEOUT_EXCEEDED[6h]) > 300` | the >50/15 m rule never saw 3,100/day |
| `ClickHouseCacheHitRateLow` | byte hit rate over 6h < 0.85 | after Phase 2 |
| `ClickHouseUnboundedTradesScans` | recording rule from a 5-min `system.query_log` probe via the ops MCP / an exporter: count of `trades` SELECTs with `read_rows > 5e6` | pins §10's 0/day target; needs the SQL exporter the tiering doc §11.2 already owes |
| `ClickHouseBackupSidecarAbsent` | `absent(up{job=~".*clickhouse-backup.*"})` | the manifest says backups run; the pod says they do not |

Dashboards: add the four shapes' rows-read-per-row-returned as a panel; Blob
bytes split finished/failed; parts created per table.

---

## 15. Second-order effects to watch

| change | could increase | check |
|---|---|---|
| 5 s flush | restart data-loss window (5 s), memory in the writer (5× batch), `insert_deduplication_token` scope unchanged | writer queue depth gauge; gap healer replay count |
| rollup counters without fees | stale fee on cards until 1.5 | `total_fees_sol` drift on a sample; time-box 1.5 to ≤1 week after 1.1 |
| cancel-on-close | none known; frees slots earlier | Code 394 (QUERY_WAS_CANCELLED) appears in `query_log` instead of 159 |
| re-sort | write amplification is unchanged (same part count); merges sort by mint (CPU-neutral); `mint`/`trader` compress better (−10…−20 GiB); dedup key semantics identical; the catch-up query reads ≤1 partition; `idx_trader` unchanged | `EXPLAIN` on the catch-up and the tape; part count and `bytes_on_disk` before/after; candles fold rate (`InsertedRows` on `candles_1s`) unchanged across the swap |
| removing 80 TiB/day of reads | the reconciler loops may run *faster* (they are budgeted per sweep, not per second): `COVERAGE_POLL_MAX_PER_SWEEP 128`, `COVERAGE_REBUILD_MAX_PER_SWEEP 1`, cohort `BUDGET_PER_SWEEP` | background-lane qps; if it rises >5 qps the budgets are the knob |

---

## 16. What this audit did not do, and what needs a decision

- **kubectl exec into the prod pod was denied by the session's permission
  policy**, so nothing was written to ClickHouse. Phase 1.5, 1.6 and all of
  Phase 2 need that access (or the ops box). Everything else is code and
  manifests.
- **Backups**: the manifest carries the `clickhouse-backup` sidecar and the
  restore doc, but the running pod has one container. Until the StatefulSet
  is re-applied and rolled, the "prod CH has no backups" P0 stands. Do this
  before Phase 2, not after.
- `processors_profile_log` (3 GiB, 167 M rows / 3 d) can be turned off
  (`log_processors_profiles=0` on the default profile) — free disk writes.
- `signature` (51% of the table) is stored with LZ4 at 1.02×; `ZSTD(1)` or
  keeping the signature only in a narrow side table are options for a later
  pass; not part of this change.
- The `wt` database exists with no tables in `pulse`'s size listing (wallet
  tracking writes `wt.fills`, `wt.token_identity`: 696 and 6,348 inserts/day) —
  outside this audit's scope.

---

## Appendix A — measurement queries (all read-only, all via the ops MCP)

```sql
-- top shapes by bytes, 24h
SELECT normalized_query_hash h, count() calls, sum(read_bytes), sum(read_rows), sum(result_rows),
       sum(ProfileEvents['ReadBufferFromAzureBytes']) azure, avg(query_duration_ms)
FROM system.query_log
WHERE event_date >= today()-1 AND event_time > now()-INTERVAL 24 HOUR AND type='QueryFinish' AND query_kind='Select'
GROUP BY h ORDER BY sum(read_bytes) DESC LIMIT 25;

-- failed queries by code
SELECT exception_code, count(), sum(ProfileEvents['ReadBufferFromAzureBytes']), sum(read_bytes), avg(query_duration_ms)
FROM system.query_log WHERE event_date >= today()-1 AND type='ExceptionWhileProcessing' GROUP BY exception_code;

-- write path
SELECT table, event_type, count(), sum(rows), sum(size_in_bytes), avg(rows) FROM system.part_log
WHERE event_date >= today()-1 AND database='pulse' GROUP BY table, event_type;

-- the proof
EXPLAIN indexes = 1 SELECT count() FROM pulse.trades WHERE mint = '<mint>';
EXPLAIN indexes = 1 SELECT count() FROM pulse.trades WHERE mint = '<mint>' AND slot >= <create_slot>;

-- age of partitions read
SELECT age_bucket, count() FROM (SELECT arrayJoin(partitions) p, dateDiff('day', toDate(parseDateTimeBestEffort(splitByChar('.', p)[-1])), today()) age_days
  FROM system.query_log WHERE event_time > now()-INTERVAL 6 HOUR AND has(tables,'pulse.trades') AND type IN ('QueryFinish','ExceptionWhileProcessing'))
WHERE match(p,'trades\\.\\d{8}$') GROUP BY multiIf(age_days<=1,'0-1d',age_days<=7,'2-7d',age_days<=30,'8-30d',age_days<=60,'31-60d',age_days<=180,'61-180d','>180d') age_bucket;

-- fee gate inputs
SELECT count() FROM pulse.mint_daily_backfill_ledger FINAL WHERE done_at < toDateTime('2026-08-13 08:33:28','UTC');
```

Prometheus: `increase(ClickHouseProfileEvents_AzureGetObject[1d])`,
`increase(ClickHouseProfileEvents_ReadBufferFromAzureBytes[1d])`,
`rate(node_disk_reads_completed_total{device="sdb"}[5m])`,
`rate(node_disk_io_time_seconds_total{device="sdb"}[5m])`,
`container_cpu_usage_seconds_total{pod="clickhouse-0"}`,
`st_indexer_mint_daily_*`, `ClickHouseErrorMetric_*`.
