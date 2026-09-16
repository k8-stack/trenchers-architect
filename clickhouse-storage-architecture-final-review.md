# Independent Review — `clickhouse-storage-architecture-final.md`

**Reviewer role:** independent principal ClickHouse / data-infrastructure reviewer.
**Document under review:** `architect/clickhouse-storage-architecture-final.md` (dated 2026-09-05, "Blob-Read-Minimising Redesign").
**Review date:** 2026-09-16. **Production footprint:** read-only (ops MCP read token, `az` read, repo, ClickHouse source at the pinned tag). Nothing was changed.

**Verdict: REQUIRES REDESIGN** of the demand model, the sizing, and the migration plan. The storage primitives the document keeps (hot/cold policy, native SLRU, no controller, backups and soft delete as P0) survive and are endorsed. The document's central causal claim is not true of the workload that is running today, its optimisation objective is mis-specified, and two of its recommendations would make the system worse. Details in §A and §L–§Q.

Labels used below: **VERIFIED** (primary source this pass), **MEASURED** (system tables / Prometheus this pass), **REPRODUCED** (re-run this pass), **SUPPORTED BY CODE**, **SUPPORTED BY CLICKHOUSE SOURCE** (`v24.8.14.39-lts`), **SUPPORTED BY PRODUCTION METRICS**, **INFERENCE**, **ESTIMATE**, **ASSUMPTION**, **UNSUPPORTED**, **INCORRECT**, **STALE** (true on 2026-09-05, not true now).

Access this pass had that the document did not: `system.query_log` (7 days, 20.9 M rows), `system.filesystem_cache` joined to `system.remote_data_paths`, `system.part_log`, `EXPLAIN indexes=1`, `az storage account`, and the ClickHouse source tree at the exact pinned tag.

---

## A. Executive review

1. **The baseline is stale by 7×.** The document's Blob figure is ~648 GB/day (2026-09-04). Blob reads have run at **4.0–6.4 TB/day** since 2026-09-08 14:00Z (last 24 h: **4.81 TB, 3.40 M GETs**; MEASURED, Prometheus + query_log agree). The step coincides with the deployment of the block-count bundler rule (`cohort_backfill.rs`, commit `40b40a2b5`, 2026-09-06).

2. **The central attribution is INCORRECT for today's workload.** The document says ~95% of Blob bytes are two raw `pulse.trades` shapes (`coverage`, `rebuild_counters`) fired because the rollup returns zero for a mint seconds old. Measured over the last 24 h: the bundle-block scan (`groupUniqArray(trader) … GROUP BY slot HAVING uniqExact(signature) >= 4`) is **79.5%** of Blob bytes; `rebuild_counters` is **8.5%**; the coverage probe is **0.1%**. The 55 k raw scans/day the document counts do happen, but the ones fired for seconds-old mints cost **~2 GB/day of Blob**, not 615 GiB. Their cost is **~5.8 TiB/day of SSD reads and ~19 query-hours/day**, which is real but is a different problem with a different fix priority.

3. **The mechanism in §5 is right about parts and wrong about bytes.** A brand-new mint does select ~208 of 1,615 parts and ~1,700 granules through the bloom false-positive floor (REPRODUCED). But those reads are served from the 45 GiB cache: the cache holds the bloom index of every cold part and the `mint.bin` false-positive granules (5.6 GiB, ~170 k hits each), and PREWHERE on `mint` stops the read there. **Young-mint scans read almost nothing from Blob.** Blob bytes come from old mints whose real data is cold: for the bundle scan, 55% of bytes are mints ≥ 60 days old, 44% are 41–60 days old (the window stranded on Blob by the pre-0040 30-day TTL), 0.1% are under 30 days.

4. **The objective is mis-specified.** The Blob account is Hot tier (VERIFIED via `az`). 3.4 M GETs/day cost about $1.50/day; egress within region is free. Minimising Blob *bytes* has almost no cost consequence. The consequences that matter are: 2,708 queries/day dying at the 60 s deadline (24 query-hours/day of wasted work, 73% of Blob bytes), sniper/bundler cohorts left unsettled by those failures, a 100%-failing pro-trader classifier, an SSD serving 150–400 MB/s and 2–6 k read IOPS of false-positive traffic, and the 1 s flush cadence writing 86 k parts/day per MV-chained table.

5. **The 150 GiB cache is UNSUPPORTED and, under the document's own TTL plan, UNSAFE.** The interactive lane admitted 68 MiB and read 68 MiB from Blob in 24 h; the background lane bypasses the cache by design. Cache size is therefore irrelevant to 98.6% of Blob bytes. The capacity model omits `transfers` at a 60-day TTL (~90 GiB when live ingestion is restored, not 6 GiB): with 150 GiB of cache the steady state is ~94% of the P20 and crosses the `move_factor` line the document itself calls the parts-bomb trigger.

6. **Two recommendations are harmful.** "Stop the heal loop" would stop the only process currently writing `pulse.transfers` (live ingestion has been dead since 2026-08-21 20:04 apart from a 23-minute window on 09-04; the healer is a forward-walking gap heal writing complete, duplicate-free days). "Reject R6 (re-heat)" dismisses the single cheapest Blob lever: 77 GiB of parts that the intended 60-day policy says should be local generate ~1.85 TB/day of reads.

7. **What is right:** keep `hot_cold` as configured; keep SLRU 0.7 and the passive-mode lane; no controller, no directory mounts; the rollup-zero fix is worth doing (as an SSD/latency fix, with the safeguards in §H); display floors are correctly bounded to non-durable readers (VERIFIED in code); backups and Blob soft delete are the P0; the transfers TTL must be aligned to 60 days; write-through is inert exactly as claimed (SUPPORTED BY SOURCE and by a zero counter).

8. **What the architecture must become:** a demand model built from the query log by shape and by mint age, a failure backoff and size gate on the bundle scan (removes ~1.5–1.7 TB/day on its own), counters served from the rollup for old mints (fee-gate repair), writer batching at 5 s, and then the structural fix the document explicitly forbids: re-sorting `pulse.trades` to a mint-leading key, which is the only change under which per-mint reads stop scaling with the size of the table. The earlier audit of 2026-09-16 (`docs/architecture/clickhouse-workload-audit-2026-09-16.md`) reached the same structural conclusion independently; this review adds the age-split and retry-concentration evidence that changes the order of its Phase 1.

---

## B. Current architecture, reconstructed independently

```
st-indexerd (one pod) ── writer: per-table Inserter, batch_size / max_batch_age 1000 ms
   │  trades inserts carry insert_deduplication_token + deduplicate_blocks_in_dependent_materialized_views=1
   ▼
ClickHouse 24.8.14.39, 1 pod, 1 RWO PVC (P20, 503.65 GiB), node aks-chpoole4, 4 vCPU / 24 Gi limit
   pulse.trades   ReplacingMergeTree(block_time)  PARTITION BY day  ORDER BY (slot, signature, event_index)
                  INDEX idx_mint bloom_filter(0.01) GRANULARITY 4, idx_trader same; TTL 60 d TO VOLUME 'cold'
   pulse.transfers  same policy, ORDER BY (mint, slot, signature, event_index), TTL 30 d (0040 half-applied)
   MVs on every trades insert: candles_1s_mv, mint_daily_mv (block_time ≥ 2026-08-07), trader_pnl_daily mv
   ▼
MergeTree parts on volume `default` (local)  →  TTL mover (born hot, perform_ttl_move_on_insert=0 on cold)
   ▼
volume `cold` = disk blob_cached (type cache, 45 GiB SLRU 0.7, 4 MiB segments, cache_on_write=1 but inert)
   over disk blob (azure_blob_storage, account trenchchcold, container ch-cold, Hot tier, soft delete OFF, versioning OFF)
   ▼
Readers: st-indexerd terminal HTTP (interactive lane, priority=1, max_threads=4)
         st-indexerd reconcilers/backfills (background lane, priority=10, max_threads=1, cache bypass)
         st-api (KOL leaderboard, internal AI, portfolio) and pro_trader_reconciler: NO lane settings (priority 0)
         humans via ops MCP / ad-hoc
```

State on 2026-09-16 14:04Z (all MEASURED):

| Item | Value |
|---|---|
| `default` disk | 503.65 GiB total, 305.62 GiB free (60.7%); used grew 163.2 → 212.6 GB between 09-05 and 09-16 (~4.0 GiB/day) |
| trades, local | 255 parts, 99.4 GiB, 632 M rows, 2026-08-06 → now |
| trades, Blob | 1,365 parts, 138.4 GiB, 870 M rows, 2024-08-20 → 2026-08-16 |
| of which "stranded" (partitions 20260718–20260816, hot under a 60-day TTL) | 821 parts, **77.1 GiB** on Blob (+36 parts / 11 GiB of the same partitions on local) |
| of which true archive (< 20260718) | 544 parts, 61.4 GiB |
| transfers, local / Blob | 30 parts / 8.1 GiB; 1,146 parts / 22.1 GiB |
| Blob objects | 54,984 blobs, 160.5 GiB; 4,400 files have cached segments |
| Cache | 10,825 segments, 44.96 GiB of 45 GiB, all DOWNLOADED; median 5,396 hits/segment, p90 1.5 M; zero-hit bytes 660 KiB |
| Cache contents by file | `signature.bin` 32.8 GiB, `mint.bin` 5.6 GiB (avg 170 k hits), `trader.bin` 5.2 GiB, `side.bin` 0.4 GiB, `skp_idx_idx_mint.idx` 1,365 segments / 24.7 MiB (avg 1.5 M hits) |
| Cache admission = eviction | 283.4 GB each since the 08-26 restart (13.3 GB/day average, spiky) |
| Blob reads, 24 h | 4.81 TB, 3.40 M GETs, 0 request errors, 282 MB/s effective per reader |
| Query mix, 24 h | ~1.02 M finished + ~3 k failed (Code 159: 2,708; 241: 70; 307: 77) |
| Parts created / day (09-14) | trades 86.6 k, mint_daily 86.5 k, trader_pnl_daily 86.5 k, candles_1s 86.6 k, holder_state 16.6 k, transfers 325 |
| Merge writes / day (compressed) | candles_1s 43.8 GiB, trades 33.1, trader_pnl_daily 30.4, holder_state 11.9, mint_daily 10.9, transfers 3.3 → ~133 GiB for ~12.5 GiB inserted |
| Node disk (node-exporter, host-cache inclusive) | reads 150–400 MB/s 5-min peaks, 2.0–6.2 k read IOPS; writes 10–45 MB/s, peak 103 MB/s |
| CPU / memory | 1.0–2.3 cores of 4; MemoryTracking 4.9 GB of 24 Gi |
| Backups | none: 1 container in the pod; sidecar in the manifest since 07-27 never applied |

Discrepancies between layers:

- **Config says** TTL 60 d for both tiered tables (0040); **the server says** trades 60 d, transfers 30 d.
- **Config says** `cache_on_write_operations=1`; **the server does** nothing with it (`CachedWriteBufferCacheWriteBytes` = 0 cumulative).
- **The writer assumes** a 30-day cold horizon (`CH_TRADES_HOT_DAYS` unset); **the server** moves trades at 60 d. The asymmetry is the safe direction (documented in 0040).
- **The manifest describes** a backup sidecar; **the pod** has none.
- **The document assumes** the P20 is lightly loaded (5% IOPS, p95 9% bandwidth from Azure Monitor); **node-exporter** shows 2–6 k read IOPS and up to 400 MB/s. Both are true: the ReadOnly host cache absorbs most reads. The document's number describes the disk; the node's number describes the working set the VM is actually serving.

---

## C. Finding-by-finding verification

| # | Document claim | Evidence | Independent verification | Confidence | Problem? |
|---|---|---|---|---|---|
| 1 | P20, 503.65 GiB usable, ReadOnly host cache | `system.disks` | total 503.65 GiB, free 305.62 GiB. Host cache not re-checked (prior `az`) | VERIFIED | Free space is now 305 GiB, not 352 |
| 2 | Used 152 / free 352 GiB | Prometheus | 198 GiB used / 305 free; +4.0 GiB/day over 11.5 days | STALE | Hot growth is ~4 GiB/day total, not 2.85 |
| 3 | Active local parts ~105 GiB (trades ~65) | `system.parts` | trades local 99.4 GiB; all tables local ≈ 150 GiB incl. `system.*` 10.6 GiB | STALE | — |
| 4 | Cold set ~153 GiB / 54 k blobs; trades 138 GiB / 1,365 parts | `remote_data_paths`, `system.parts` | 160.5 GiB / 54,984 blobs; trades 138.44 GiB / 1,365 parts; transfers 22.1 GiB / 1,146 | VERIFIED | transfers cold grew 7 GiB (heal partitions moved 09-08..09-15) |
| 5 | Growth trades ~2.85 GiB/day, rows never deleted | `system.parts` hot band | 88.5 GiB over 31 days = 2.85 GiB/day | VERIFIED | Omits transfers (~1.5 GiB/day when live) |
| 6 | E4ps_v6 4 vCPU / 32 GiB; disk ceiling 6,400 IOPS / 212 MB/s | pod spec; Azure docs | pod limits 4 CPU / 24 Gi | VERIFIED (partial) | — |
| 7 | Disk consumption: IOPS 5% max, bandwidth 54% max, p95 9% | Azure Monitor (not re-run) | node-exporter: 2–6.2 k read IOPS, 150–400 MB/s reads | INFERENCE | Host cache masks the disk; the *VM* is serving a heavy read working set. Do not plan on "idle disk" |
| 8 | Memory not bound | Prometheus | 4.9 GB tracked | VERIFIED | — |
| 9 | 1 pod, 1 RWO PVC, no replication | pod detail | one container, StatefulSet, PVC `clickhouse-data` | VERIFIED | — |
| 10 | No backups; soft delete off; versioning off | pod detail; `az storage account blob-service-properties` | 1 container; `deleteRetentionPolicy.enabled=false`; `isVersioningEnabled=null` | VERIFIED | P0 stands |
| 11 | `hot_cold`: move_factor 0.10, ttl_move_on_insert false, prefer_not_to_merge on cold | `system.storage_policies` | exactly as stated (cold volume: 0 / 1) | VERIFIED | — |
| 12 | `blob_cached` 45 Gi SLRU 0.7, 4 MiB, hits_threshold 0, bg threads 0, cache_on_write 1 | manifest + `FilesystemCacheSize` | 44.96 GiB resident of 45; manifest confirms | VERIFIED | `filesystem_cache_settings` table not read (proxy flake), manifest used |
| 13 | Cache saturated; admission = eviction ~7.7 GB/day | Prometheus counters | saturated; 283.4 GB admitted = 283.4 GB evicted since restart (13.3 GB/day) | VERIFIED (mechanism) / STALE (rate) | — |
| 14 | trades DDL (ReplacingMergeTree, day partitions, slot-led key, bloom 0.01/4, TTL 60 d, no projections) | `system.tables` | identical | VERIFIED | — |
| 15 | transfers TTL 30 d; 0040's second ALTER unapplied | `system.tables`; migration file | TTL 30 DAY; file contains both ALTERs | VERIFIED | — |
| 16 | `CH_TRADES_HOT_DAYS` unset → 30 d | manifest; `clickhouse.rs:575-584` | no such env; default 30, clamp 30..180 | VERIFIED | — |
| 17 | Write-through on TTL moves is inert (disk flag AND query setting; moves use global write settings) | source | `CachedObjectStorage.cpp:95-97` (AND), `Settings.h:791` (default false), `MergeTreeData.cpp:7847` (global context write settings); `system.settings` shows 0; `CachedWriteBufferCacheWriteBytes`=0 | SUPPORTED BY SOURCE + MEASURED | — |
| 18 | `keep_free_space_size_ratio` is relative to `max_size`; `max_size_ratio_to_total_space` absent | source | `FileCache.cpp:92`; no such key in `FileCacheSettings.cpp` | SUPPORTED BY SOURCE | — |
| 19 | Two parser bugs: `write_cache_per_user_id_directory` overwrites `slru_size_ratio`; `keep_free_space_remove_batch` overwrites elements ratio | source | `FileCacheSettings.cpp:80-81, 89-90` | SUPPORTED BY SOURCE | — |
| 20 | SLRU protected/probationary split by `slru_size_ratio`; `FilesystemCacheSizeLimit` counted per priority | source | `SLRUFileCachePriority.cpp:35-40`; `IFileCachePriority.cpp:21` | SUPPORTED BY SOURCE | — |
| 21 | Blob ~648 GB/day, ~833 k GETs; cache served 7.57 TB; hit ratio 92% | Prometheus 24 h | **4.81 TB/day, 3.40 M GETs**; cache 7.5–11 TiB/day; byte hit ratio ~65–70% | **STALE / INCORRECT as a baseline** | Step change on 2026-09-08 14:00Z |
| 22 | Background lane is ~98% of Blob bytes and admits 0 B | query_log by `Settings['priority']` | 4.36 of 4.42 TiB = 98.6%; admitted 127 KiB | VERIFIED | — |
| 23 | ~95% of Blob bytes are `coverage` + `rebuild_counters`; 53.5 k scans/day | query_log by `normalized_query_hash` | counters 421 GiB (8.5%), coverage 4 GiB (0.1%); scans 55.6 k/day | **INCORRECT** (today) | The bundle-block scan is 79.5% |
| 24 | These scans fire because the rollup returns zero for seconds-old mints | code + query_log by mint age | counters: 25,115 of 29,766 runs are for mints < 1 h old (85%) — but they read **1.7 GB** of Blob total; the other 15% (old / create-less mints) read 419 GB | SUPPORTED BY CODE; Blob magnitude **INCORRECT** | Old-mint counters scans exist because the counters rollup tier is gate-closed by construction (`admits(CountersAndFees) = history_complete && fees_current`, `mint_daily.rs:435-438`; cutover 08-07 < `FEE_MODEL_MIN_CUTOVER` 20260814) |
| 25 | Failing queries are 64–68% of Blob bytes, mostly Code 159 | query_log | 3.38 TB of 4.42 TiB = 73%; 2,708 Code 159 | VERIFIED | — |
| 26 | `WHERE mint = ?` selects ~165–218 of ~1,541 parts even for a nonexistent mint | `EXPLAIN indexes=1` | 2-hour-old mint: Skip idx_mint 208/1,615 parts, 1,717/191,058 granules | REPRODUCED | — |
| 27 | Therefore young-mint lookups touch Blob through the FP floor (§5) | cache contents + query_log age split | FP granules hit `mint.bin` under PREWHERE; those segments are cache-resident (5.6 GiB, 170 k hits). Bundle scan < 30 d: 5 GB Blob of 3.83 TiB; counters < 1 h: 1.7 GB of 421 GiB | **INCORRECT for Blob bytes; correct for SSD bytes and parts touched** | This inverts the design's lever ordering |
| 28 | 97% of lookups < 7 d, 99.8% < 60 d, 0.23% > 60 d | prior pass (A, B) | true of terminal lookups; **not** of the lane that reads Blob: bundle scan runs are 80% for mints ≥ 30 d or without a create row; Blob bytes 55% ≥ 60 d, 44% 41–60 d | INCORRECT as a residency premise | The document sized residency on the wrong population |
| 29 | 80% of cache bytes re-read 65+ times; 0-hit ~5% | `system.filesystem_cache` | median 5,396 hits; zero-hit 660 KiB (0.001%) | VERIFIED | — |
| 30 | Floored probe 262 MiB / 173 ms vs 607 MiB / 461 ms | in-repo comment | not re-run | IN-REPO MEASUREMENT | Plausible; SSD bytes, not Blob |
| 31 | Interactive shapes carry time predicates; full-history trader roll-up is unbounded | code inventory | confirmed (`traders.rs:423-463`, `_full` variant) | VERIFIED | The unbounded roll-up reads ~1.6 GB per run (2.75 TB/day) — from cache/SSD, 68 MiB/day from Blob |
| 32 | Durable coverage probe is never floored; boundary enforced structurally | code | `coverage_durable` takes no floor; only `coverage_for_scheduling` is floored and its result reaches only `history_decision`; pinned by tests `trade_backfill.rs:9400-9433` | VERIFIED | — |
| 33 | transfers: no new block_time since 08-15; heal loop inserts ~5.4 M rows/day into partition 20260815; crosses TTL 09-14 | `system.parts`, `part_log`, `ingest_time` | live rows stop 2026-08-21 20:04 (plus 09-04 12:05–12:28). The healer is `gap_heal.rs` walking forward; it has written complete days 20260817–20260821 (14.4 M rows in 20260821, all ingested 09-14..09-16, **zero duplicates**). Partitions 20260808–20260816 moved to Blob 09-08..09-15 as 2–4 merged parts each (no parts bomb) | **STALE and mis-characterised** | "Stop the heal loop" would stop the only transfers writer |
| 34 | Merges 100% local; ~350 GiB/day written | `part_log` | 100% local; ~133 GiB/day compressed (~250 GiB uncompressed) | VERIFIED (mechanism) | — |
| 35 | 150 GiB cache: "touched cold set with headroom" | none measured | interactive lane: 68 MiB Blob and 68 MiB admitted in 24 h; 7-day admitters are one ad-hoc query (48 GB), the trader roll-up (26 GB), another ad-hoc (20 GB). Background lane bypasses. | **UNSUPPORTED** | See §E |
| 36 | parts_hot at steady state ≈ 211 GiB (transfers 6) | arithmetic | transfers at 1.5 GiB/day × 60 d ≈ 90 GiB when live; non-tiered ~28 + system ~11 | **INCORRECT** | ≈ 300 GiB; 150 GiB cache does not fit |
| 37 | Extending TTL rejected: 99.8% of lookups < 60 d | premise #28 | premise false for the Blob-reading lane | UNSUPPORTED reasoning, conclusion partly right (§I) | — |
| 38 | R6 re-heat rejected: "≈ 0 additional" | none | 77 GiB stranded parts generate ~1.85 TB/day of Blob reads (bundle scan 41–60 d buckets) | **INCORRECT** | Cheapest Blob lever |
| 39 | Projection 0036 not applied | DDL | no projections on trades | VERIFIED | — |
| 40 | Gate open, all gap gauges 0 | Prometheus (prior) | `st_indexer_mint_daily_gate_open` not re-read; code shows the counters tier is closed regardless | PARTIAL | See #24 |
| 41 | Blob GET cost small; tier inferred | `az` | **Hot tier VERIFIED**; 3.4 M GETs/day ≈ $1.50/day; Storage line $249 MTD for all storage | VERIFIED | Objective mis-specified (§A.4) |
| 42 | "No step after which the system is worse than today" | plan | stopping the healer (§6.4) and 150 GiB with transfers live (§13) both make it worse | INCORRECT | — |

---

## D. Query audit

Full runtime inventory (every ClickHouse statement in `st-indexer`, `st-api`, `st-wallet-tracking`; `st-ai` has no client; `st-botd`/`st-ws-server`/`st-analysis` none) was built this pass; the table below is the Blob- and SSD-relevant subset. Window: 24 h ending 2026-09-16 14:04Z. "Cache" = bytes read from `blob_cached`; "Blob" = bytes from Azure.

| Shape (call site) | Class | Runs | Failed | Blob | Cache | Bound? | Partition prune | Lane |
|---|---|---:|---:|---:|---:|---|---|---|
| bundle-block scan `groupUniqArray(trader) … GROUP BY slot HAVING uniqExact(signature) >= 4` (`cohort_backfill.rs:527`) | reconciliation | 15,057 | 1,178 | **3.83 TiB** | 4.79 TiB | **no** (whole history by design) | none | bg, bypass, 60 s |
| `rebuild_counters` (`trade_backfill.rs:2382`) | reconciliation | 29,766 | 778 | 421 GiB | 3.31 TiB | no | none | bg, bypass, 60 s |
| `max(price)` ATH seed (`trade_backfill.rs:2155`) | background | 3,292 | 2 | 67 GiB | 360 GiB | no | none | bg |
| mint_daily ledger verify `uniq(slot,signature,event_index)` per day (`mint_daily.rs:900`) | maintenance | 107 | 0 | 29 GiB | 18.5 GiB | by day | yes (10/1,620 parts, REPRODUCED) | bg, 240 s |
| ad-hoc `count() WHERE signature=?` (human) | ad-hoc | 1 | 1 | 18 GiB (admitted 18 GiB) | 6 GiB | no | none | none, 600 s |
| bundle-block scan, venue-scoped | reconciliation | 359 | 1 | 12 GiB | 46 GiB | no | none | bg |
| transfers airdrop scan (`cohort_backfill.rs` `ch_transfers_sql`) | reconciliation | 359 | 0 | 6 GiB | ~0 | LIMIT 20000 | none | bg |
| coverage probe `min/max/count` (`trade_backfill.rs:1904`) | background | 25,852 | 888 | 4 GiB | 2.54 TiB | optional floor | none | bg, 5 s |
| launch-window buys `slot BETWEEN` (`cohort_backfill.rs:374`) | reconciliation | 15,407 | 0 | 1.3 GiB | 2 GiB | **yes** (PK range) | n/a | bg |
| `min(slot)` cohort birth probe (`cohort_backfill.rs:563`) | reconciliation | 2,271 | 0 | 0.2 GiB | 206 GiB | no | none | bg |
| trader roll-up, full history (`traders.rs:423`, `_full`) | interactive | 1,663 | 1 | 68 MiB | 189 GiB | no | none | interactive, 8 s |
| trader roll-up, 7-day | interactive | 1,662 | — | 0 | 0 (hot) | yes | yes | interactive |
| pro-trader classifier 28-day all-mint scan (`pro_trader_reconciler.rs:239`) | analytics | 10 / 7 d | **10 / 10** | 1 GB | 18 GB | 28 d | yes | **none** (priority 0), 1,800 s |
| creates/graduations/coverage/holder point reads | interactive | ~800 k | ~0 | 0 | 0 | yes | n/a | mixed |

Additional read-amplification instances found that the document does not list:

- **Retry concentration.** For the bundle scan, mints with ≥ 7 runs/day (~50 mints) account for **~1.7 TB/day** (40% of all Blob bytes). The worst single mint ran 125 times in 24 h (every ~11.5 min = the sweep's `RECHECK` of 600 s), failed 125 times, and read 568 GB. Cause: a failed block scan leaves `blocks_complete=false`, the cohort stays unsettled, and `reconstruct_cohort` re-runs it on the next sweep with **no failure backoff** (`cohort_backfill.rs` `ch_bundle_blocks` → `warn!` and `None`; contrast `coverage_gated`, which has `probe_admission` with exponential cooldown and recorded 27,935 skips / 902 trips in 24 h).
- **Legacy re-derivation wave.** `pulse.cohorts` holds 3.08 M rows with `anchored=1` (pre-rule-v2) and 375 k with `anchored=2` written since 2026-09-08 07:23. Every legacy row that becomes visible or trades is followed by one full-history block scan. This wave is why the Blob step on 09-08 exists; at ~7.5 k distinct mints/day it is not transient.
- **Lane-blind heavy readers.** `pro_trader_reconciler::classify_sql`, `st-api` KOL day-chunk sweep, `internal_ai` market reads, backfill `day_insert_sql` run at priority 0 with no cache-bypass. The classifier has failed 10 of its last 10 runs (avg 231 s, max 533 s) — the product label it feeds is stale.
- **Interactive full-history trader roll-up** reads ~1.6 GB per run (2.75 TB/day) from SSD; 20 s in-process cache. A floor helps here (SSD), the Blob share is already ~0.
- **Abandoned queries** are not cancelled (`cancel_http_readonly_queries_on_client_close=0`, `system.settings`). Magnitude not measurable from query_log; the earlier audit's 12 TiB/day estimate is UNVERIFIED.
- **`SELECT *`** appears once at runtime (cold export to S3), deliberately. **`FINAL`** is confined to point lookups and the day-seed backfills. No unnecessary FINAL on serving paths.

---

## E. Storage audit (SSD / cache / Blob)

**What the cache actually holds and why it works.** 45 GiB, 100% downloaded, 99.999% re-read. Contents are dominated by `signature.bin` (32.8 GiB) admitted by the interactive trader roll-up and by ad-hoc queries, plus the two files every unbounded per-mint query touches on every cold part: `skp_idx_idx_mint.idx` (one segment per cold part, 1.5 M average hits) and the false-positive granules of `mint.bin` (5.6 GiB, 170 k hits). The cache is therefore doing exactly the job that keeps young-mint scans off Blob. It is not "only a transient query cache"; the document's §4 framing is wrong about today's cache and right about what a bigger cache would be.

**Why 150 GiB buys nothing measurable.** Blob bytes by lane in 24 h: background/bypass 4.36 TiB (never admitted by design), interactive 68 MiB, ad-hoc 18 GiB (one query). Interactive admission 68 MiB. The 13 GB/day of churn is ad-hoc and roll-up traffic re-downloading 4 GB/day. A cache of any size changes at most ~4 GB/day of Blob unless the background lane's admission policy changes; and if that lane admitted with its current shapes (1,650 old mints/day, several GB each for the big ones), the touched set is hundreds of GB/day and 150 GiB churns too. **Cache size is downstream of the admission and query decisions, not upstream of them.**

**Capacity model, corrected.**

```
parts_hot  = trades 60 d × 2.85 ≈ 171
           + transfers 60 d × ~1.5 (when live) ≈ 90      ← document used 6
           + non-tiered ≈ 28 (candles_1s 12.8, trader_pnl_daily 7, holder_state 2.6, …)
           + system.* ≈ 11
           ≈ 300 GiB                                      ← document used 211
FREE_FLOOR = 100 GiB (document's own rule)
cache_max  = 503.65 − 300 − 5 − 100 ≈ 98 GiB
```

The current 45 GiB is inside the envelope; 150 GiB is not once transfers ingestion is restored (steady state ~94% used, past the 10% `move_factor` line at ~50 GiB free). Even with transfers dead, 150 GiB leaves ~120 GiB free against a 100 GiB floor, i.e. no margin for a merge storm or spill.

**SSD load.** The VM is serving 150–400 MB/s of reads and 2–6 k read IOPS (node-exporter, host-cache inclusive). The cache read counter alone is 7.5–11 TiB/day (87–130 MB/s average), of which ~5.8 TiB/day is the counters/coverage false-positive floor and ~4.8 TiB/day the bundle scan. This is the real "storage" cost of the slot-ordered key. The ReadOnly host cache is absorbing it today; the document's 5%/9% disk figures describe what leaks past the host cache. Any plan that grows the resident working set (150 GiB cache, more tables, more chains) should assume the host cache stops absorbing it and the P20's 2,300 IOPS become the ceiling. **ASSUMPTION to verify:** the E4ps_v6 host cache size and hit rate (not exposed in Prometheus).

**Blob.** Hot tier, 0 request errors, 282 MB/s effective. GET cost ≈ $1.50/day at 3.4 M/day. Bytes are free within region. The stranded window (77 GiB, partitions 20260718–20260816) produces ~1.85 TB/day of reads; it ages past 60 d between 09-16 and 10-15, so its cost decays on its own; re-heating it is worthwhile only for partitions ≥ 20260801 (~45 GiB) and only if done this week.

---

## F. Read amplification analysis

Where unnecessary bytes come from, ranked by bytes:

1. **Failed bundle scans on huge mints, retried every 600 s** — 2.85 TiB/day Blob (Code 159 at 60 s, p50 2.2 GB and p90 6 GB read before dying, p50 81 M rows). ~50 mints. Cause: no backoff, no size gate, whole-history GROUP BY on a single thread reading from Blob at ~40–170 MB/s. Waste: 100%.
2. **Successful bundle scans on old / create-less mints** — 0.98 TiB/day Blob. The rule ("any block with ≥ 4 distinct buy txs") is whole-history by design; 55% of bytes are ≥ 60-day-old mints, 44% are the stranded 41–60 d window. Legitimate reads at the wrong volume: one full-history scan per legacy cohort, plus 2–5 repeats/day per mint because the sweep re-asks before the cohort settles.
3. **`rebuild_counters` for old / create-less mints** — 419 GiB/day Blob, 3.3 TiB/day SSD. Cause: counters rollup tier gate-closed by construction; every rebuild is a raw scan. Fix is the fee-gate repair / fee-free tier, not the rollup-zero flag.
4. **False-positive floor for young mints** — ~5.8 TiB/day SSD (counters + coverage), ~4 TiB/day SSD (bundle scans on young mints), ~0 Blob. Cause: `ORDER BY slot` + bloom 1% over ~47 k index blocks. Grows with part count. Fix: mint-leading sort key (structural) or bloom retune (mitigation); rollup-zero authoritative removes the young-mint counters/coverage share.
5. **Interactive full-history trader roll-up** — 2.75 TB/day SSD, 68 MiB Blob. Floor at anchored create slot + 7-day default already exists; the `_full` refresh is the cost.
6. **ATH `max(price)` lifetime scans** — 67 GiB Blob, 360 GiB SSD. `TERMINAL_ATH_SUMMARY_READ=0`; 0038 backfill never verified.
7. **Ad-hoc human queries** — 18–48 GB Blob each, admitted into the cache (they evict the protected working set: the document's "cache pollution" hazard, demonstrated three times this week).
8. **Pro-trader classifier** — 0.64 TB SSD per 7 days, 100% failing.

---

## G. Write amplification analysis

MEASURED (`system.part_log`, 2026-09-14, a full day):

| Table | NewPart/day | Rows inserted | Bytes inserted | Merge writes | Amplification (compressed) |
|---|---:|---:|---:|---:|---:|
| candles_1s | 86,578 | 7.8 M | 0.9 GiB | 43.8 GiB | 48× |
| trader_pnl_daily | 86,474 | 17.2 M | 1.5 GiB | 30.4 GiB | 21× |
| trades | 86,579 | 20.7 M | 3.8 GiB | 33.1 GiB | 8.6× |
| mint_daily | 86,474 | 6.0 M | 1.6 GiB | 10.9 GiB | 6.8× |
| holder_state | 16,606 | 68.9 M | 3.6 GiB | 11.9 GiB | 3.3× |
| transfers (heal) | 325 | 7.8 M | 0.9 GiB | 3.3 GiB | 3.7× |

Cause: `DEFAULT_MAX_BATCH_AGE_MS = 1000` (`clickhouse.rs:398`), `CH_WRITER_MAX_BATCH_AGE_MS` unset; every 1 s flush creates one part in `trades` and, through the MV chain, one part each in `candles_1s`, `mint_daily`, `trader_pnl_daily` (identical NewPart counts prove the chain). ~240 rows per trades part. Merge writes ≈ 133 GiB/day compressed for 12.5 GiB inserted.

**Could the proposed architecture move the bottleneck to SSD writes?** Write-through on TTL moves adds ≈ 2.85 GiB/day of cache writes (trivial). A 150 GiB cache does not change write volume. The projection 0036 with `deduplicate_merge_projection_mode='rebuild'` adds ~1–1.5 GiB/day (ESTIMATE) of projection rebuilds on every trades merge, i.e. under 5% of today's merge writes; acceptable if it were needed. **The write side's actual problem is the flush cadence**, which the document does not mention. A 5 s cadence (already prepared on branch `fix/clickhouse-writer-batching-and-alerts`) cuts parts and merges ~80% with a bounded crash-loss window covered by the gap healer. SSD write bandwidth (10–45 MB/s average, 103 MB/s peak vs 150 MB/s) is not the bottleneck; part churn and merge CPU/IOPS are.

TTL moves: transfers moved 8 parts / 35 M rows in three days at 0.35–18 s per part; trades' first post-0040 moves start ~2026-10-05 at ~3 GiB/day. Parts arrive on Blob merged (2–4 parts per day partition), so the parts-bomb invariant holds as long as the writer's old-partition lane keeps its rules.

---

## H. Correctness review

### H.1 Rollup zero as authoritative

**Can there be a legitimate state where the rollup says zero while raw `pulse.trades` has rows?** Yes, three ways:

1. **Commit visibility window.** The main-table part is committed and visible before the MV target parts of the same INSERT are committed. A probe landing in that window sees rows in trades and zero in mint_daily. Duration: milliseconds to the length of the MV insert; probes fire ~1 s after creation (document's own "birth race"), so this is exactly the moment the probe runs. Consequence under `on`: a false "zero" for a mint that has rows.
2. **MV failure with source success.** The writer sets `insert_deduplication_token` and `deduplicate_blocks_in_dependent_materialized_views=1` (`clickhouse.rs` `trade_insert_options`, VERIFIED), so a retry re-pushes to the MVs with view-scoped tokens and repairs a transient MV failure. A *persistent* MV failure (broken DDL, memory cap) leaves trades populated and mint_daily empty for the outage. The day-level fold gate (`fold_candidates_sql` + `dedup_rows_sql`, every 270 s) closes the rollup verdict when a day's fold ratio degrades, so this is bounded to the gate's detection latency and granularity (a day, all mints).
3. **Pre-cutover mints** (block_time < 2026-08-07): the MV filter excludes them; the 0019/0022 backfill ledger vouches for them; the gate fails closed on any unledgered day. Correct as designed.

**Verdict on the three-state flag:** `off/shadow/on` is the right instrument, but `on` needs two additions the document lacks: (a) a **re-probe**: a zero must never settle a mint permanently; the next sweep must re-ask the rollup (counters are raise-only, so a late correction is safe; scheduling decisions built on `cnt == 0` must be re-evaluated); (b) **`shadow` must measure disagreement by mint age**, because the window in (1) only bites within seconds of creation, and a 0.1% aggregate threshold would hide a 100% disagreement rate in the first two seconds. Also reclassify the fix: it removes ~5.8 TiB/day of SSD reads and ~19 query-hours/day, and ~2 GB/day of Blob.

### H.2 Query floors

`create_slot` can be wrong (provisional creations, `anchored_create_slot` is `None` then and no floor is applied; VERIFIED). A wrong *anchored* slot is detectable only through the unfloored durable probe's `have_from < birth_slot` cross-check, which the code preserves structurally (`coverage_durable` has no floor parameter; tests pin it). No persisted computation reads a floored result (VERIFIED by the inventory, §D and sub-agent report items (b)(c)). Forks/reorgs: trades are written from finalized/confirmed blocks and the slack (`CREATE_SLACK_SLOTS`) covers ordering skew; a block_time floor of `create_time − 1 h` is generous. **Floors are safe for display and scheduling reads.** They are **not** a Blob lever (young mints already read ~0 Blob); they are an SSD/latency lever, and worth shipping on that basis.

### H.3 TTL and transfers

Both tables must share the horizon before `CH_TRADES_HOT_DAYS` moves (0040's own rule; VERIFIED in the migration text and `clickhouse.rs:741`). The document's "TTL fuse on 2026-09-14" did not detonate: partitions 20260808–20260816 were moved as 2–4 merged parts each. The healer is writing complete days and is now at 20260821; at ~100 rows/s it writes ~8.6 M rows/day against a live rate of ~15 M/day, so **it cannot catch up while live ingestion stays off**. The correct action is to restore live transfers ingestion, not to stop the healer.

### H.4 Projection 0036

Serves exactly two shapes (`min/max/count` and `min(slot)`): 28 k runs/day, 4.2 GiB Blob, ~5.8 TiB SSD. Does not serve `rebuild_counters` or the bundle scan (needs `trader`, `signature`, `side`). Cost: a mutation over 1,365 Blob parts, `rebuild` mode on every merge. Under a mint-leading sort key it is redundant. **Recommendation: do not apply; superseded by the re-sort. If the re-sort is refused, apply it (data-gated as the document says) and accept that it fixes 0.1% of Blob and ~50% of the false-positive SSD tax.**

---

## I. Reliability review

**If the PVC disappears now:** cold parts (138 GiB trades, 22 GiB transfers) are recoverable only if the local metadata map (`disks/blob/`) can be rebuilt — with no `object_disks/` backup it cannot; the blobs exist but ClickHouse cannot address them without the metadata. Hot parts (99 GiB trades, 8 GiB transfers, ~28 GiB rollups and point tables, `pulse.cohorts` 3.45 M rows, `pulse.coverage`, `creates`) are **lost with no copy anywhere**. RPO is infinite, RTO undefined. The document's diagnosis is correct and remains the P0. Blob soft delete off means a bad `DROP`/`DELETE` or a bug in the mover is also irreversible.

**Blob outage today:** 4.4 TiB/day of background reads fail; cohort backfill, counters for old mints, ATH seeds stall; interactive paths are unaffected (68 MiB/day from Blob). TTL moves retry; the disk fills at ~4 GiB/day against 305 GiB free (~75 days). After the corrections in §M, the background lane's Blob dependence shrinks to first-touch reads of old mints.

**Blob throttling:** 0 errors observed; single-threaded readers make a 60 s deadline the effective throttle. After backoff and size gates, a slow Blob degrades cohort settle latency, nothing else.

**Cache loss:** re-warm cost today is the FP-floor set (index + `mint.bin` ≈ 6 GiB, minutes) plus whatever the trader roll-up re-touches; harmless. Cache full: by construction. Cache corruption: rescan discards non-downloaded segments (native).

**Pod restart / node replacement:** PVC reattaches; cache and parts intact; the PDB (`minAvailable: 1`) currently blocks cluster upgrades, which is a separate operational debt that the backup stack unblocks.

**Single node:** acceptable for now. CPU 25–55%, memory 20%, disk 60% free. Availability risk is one node's failure (minutes with PVC reattach); the unacceptable risk is durability, not availability. Replication would double write and merge cost for a system whose actual incident history (parts bomb, full disk, rollup gate) is caused by query and write shape, not by node loss. Revisit after backups exist and after the sort-key fix, when a read replica would be the next step for isolation of background scans.

---

## J. Scalability review

The cost of every `WHERE mint = ?` on the slot-ordered table is proportional to the **number of parts × bloom false-positive rate × granularity**, not to the mint's own size. Parts on Blob never merge; the count grows by the number of merged parts per day partition that age out (2–5/day). Projection:

| Horizon | Cold parts (ESTIMATE) | FP granules per lookup | SSD bytes per lookup (today ~150 MB) | Hot volume at 60 d TTL |
|---|---:|---:|---:|---:|
| today | 1,365 | ~1,700 | 150 MB | 99 GiB trades |
| +30 d | ~1,470 | ~1,830 | 160 MB | 171 GiB trades + transfers |
| +90 d | ~1,680 | ~2,100 | 185 MB | steady |
| +180 d | ~2,000 | ~2,500 | 220 MB | steady |
| +365 d | ~2,600 | ~3,250 | 290 MB | steady |

At today's ~75 k per-mint scans/day, SSD reads from the false-positive floor alone go from ~10 TiB/day to ~20 TiB/day within a year; a second chain or a second venue table doubles it again. Neither a bigger cache nor a longer TTL changes this slope; only the sort key (or, partially, a tighter bloom filter) does. Under a mint-leading key, per-mint reads are O(mint size) and the slope is flat; Blob reads become first-touch reads of old mints somebody actually opens.

Where the current topology stops scaling first: (1) host-cache/SSD read IOPS (already 2–6 k against a 2,300 IOPS disk); (2) merge CPU from the 1 s flush (86 k parts/day/table); (3) single-threaded background reads against a 60 s deadline. CPU, memory, network and Blob have headroom.

---

## K. Adversarial failure review

| Scenario | What breaks | What continues | Data lost | Recovery / rollback | Alert |
|---|---|---|---|---|---|
| Blob outage | background scans of old mints; TTL moves | inserts, merges, interactive reads (99.99% cache/hot) | none | automatic on return; disk runway ~75 d | `ClickHouseBlobUnavailable` (to add) |
| Blob latency ×10 | bundle scans time out more; retry storm intensifies without backoff | everything else | none | backoff (§M) makes this self-limiting | timeouts-by-shape (to add) |
| Cache disabled / lost | FP-floor traffic goes to Blob: ~10 TiB/day (!) | correctness unchanged | none | re-warm in minutes | eviction/admission panel |
| PVC loss | all hot data, all metadata | nothing until restore | **everything hot, and cold addressability** | none today; backups P0 | none today |
| Pod restart | 1–3 min | — | ≤ 1 s of unflushed rows (5 s after batching change), healed by gap_heal | — | — |
| 10× interactive traffic | SSD IOPS first | — | — | — | disk busy |
| 10× write traffic | merge pool, parts per partition (`parts_to_throw_insert`) | — | inserts throw at 3,000 parts/partition | batching, more merge threads | `MaxPartCountForPartition` |
| 10× cold-data growth | FP floor ×10 per lookup under the current key | — | — | re-sort is the only fix | — |
| Repeating 200 GiB scan (ad-hoc) | evicts protected working set (seen: 48 GB admitted by one query) | — | — | `SYSTEM DROP FILESYSTEM CACHE` or wait; set `cache_hits_threshold=1` only under a measured event | 0-hit share alert (to add) |
| MV lag / failure | rollup-zero `on` would under-count until the fold gate closes | raw fallback | none | gate fails closed; shadow disagreement | gate gauges exist |
| Wrong create-slot anchor | floored display reads under-report | durable probe unfloored exposes it via `have_from < birth_slot` | none persisted | re-anchor path exists | — |
| TTL move failure | parts stay hot; disk grows | — | none | fix Blob; runway 75 d | `MovePart` errors (to add) |
| Backup failure / restore failure | RPO grows silently | — | — | rewrite backup alerts on `absent()` (document's Phase 0 is right) | — |
| Merge backlog | parts per partition climbs | — | none | batching cuts inflow 80% | existing >100 warning |
| Rollup disagreement under `on` | wrong zeros for mints in the visibility window | raw fallback when `off` | none if re-probed | flag `off` | shadow counter |

---

## L. Proposed architecture review: what survives

| Document element | Status | Why |
|---|---|---|
| `hot_cold` policy unchanged (move_factor 0.10, born-hot, no cold merges) | **UNCHANGED** | Verified correct on 24.8; parts-bomb invariant holds |
| Native SLRU 0.7, passive-mode background lane | **UNCHANGED** | Cache is doing its job (§E) |
| No controller, no directory mounts, no custom residency manager | **UNCHANGED** | Agreed |
| Backups + `object_disks/` + Blob soft delete as P0 | **UNCHANGED** (raise urgency) | RPO infinite today (§I) |
| transfers TTL → 60 d before any `CH_TRADES_HOT_DAYS` change | **UNCHANGED** | Verified rule |
| Rollup zero authoritative, three-state flag | **MODIFIED** | Keep; add re-probe and age-bucketed shadow; reclassify as SSD/latency fix (§H.1) |
| Display floors on anchored create slot | **MODIFIED** | Keep for SSD/latency; drop the Blob claim |
| 60-day TTL | **MODIFIED** | Keep the number; correct the capacity model (transfers ≈ 90 GiB) |
| `max_size` 45 → 150 GiB | **REMOVED** | Unsupported and unsafe under the corrected model; ceiling ≈ 95 GiB; no measured benefit until admission changes |
| `enable_filesystem_cache_on_write_operations=1` | **DEFERRED** | Inert claim verified; benefit unmeasured (first-touch of dead mints ≈ 0); costs probationary churn |
| `background_download_threads 2` | **DEFERRED** | Harmless; no evidence it matters; do not bundle into the one restart |
| Per-shape background admission | **MODIFIED** | Only after a failure backoff exists; decide per shape from repeat ratio (document's own gate) |
| Projection 0036, data-gated | **DEFERRED / superseded** | §H.4 |
| "Stop the heal loop" | **REMOVED** | Harmful (§H.3) |
| R6 re-heat rejected | **REMOVED** | Cheapest Blob lever while it lasts (§E) |
| Attribution model §2 and reduction model §10 | **REMOVED** | Rebuilt (§D, §F) |
| Success metrics §21 | **MODIFIED** | Blob bytes/GETs stay as a *secondary* metric; primary set in §O |
| Rejection of re-partitioning/re-sorting `pulse.trades` (§23) | **REMOVED** | It is the structural fix (§J) |

---

## M. Required changes

Format: original decision → problem → evidence → why it fails → required correction → impact.

**M1. Attribution and lever ordering.** Original: S1 (rollup birth-race) = 95% of Blob; fix it first. Problem: not true today. Evidence: §D table; age split. Why it fails: the plan would ship, Blob would fall by ~10% (counters' old-mint share only if the fee gate is also fixed), and the team would conclude the model was wrong. Correction: lever order becomes (1) bundle-scan failure backoff + size gate, (2) counters from the rollup for old mints (fee-gate repair), (3) writer batching, (4) rollup-zero shadow/on + floors (SSD), (5) re-sort. Impact: −1.5 to −1.7 TB/day from (1) alone; −0.4 TB/day and −3.3 TiB/day SSD from (2).

**M2. Bundle-block scan (NEW).** Add the same exponential failure backoff as `coverage_gated` (`probe_admission`), a **size gate** (skip or route to a bounded/tiered path any mint whose `mint_daily` trade count exceeds a threshold; the rule needs per-slot buy counts, which a small `(mint, slot)` aggregate MV can serve for post-cutover mints), and a **rate limit on legacy re-derivation** (3.08 M legacy rows). Consider `read_from_filesystem_cache_if_exists_otherwise_bypass_cache=0` for this shape only after backoff, measured by repeat ratio. The floor at the anchored create slot (earlier audit's 1.3) is correct but nearly Blob-neutral for this shape; ship it for parts count and SSD.

**M3. Counters for old mints (NEW).** Serve `rebuild_counters` from the rollup's History tier without the fee leg, and repair the fee gate (re-cut the MV to 2026-08-14 and reseed 15 days) as in the earlier audit's 1.1/1.5. Evidence: 419 GB/day Blob and 3.3 TiB/day SSD from non-young mints; gate closed by construction (`mint_daily.rs:435-438`).

**M4. Cache sizing.** Original: 150 GiB. Correction: leave 45 GiB; re-derive after M2's admission decision using `cache_max = usable − parts_hot(300) − 5 − 100 ≈ 95 GiB` as the hard ceiling on a P20; set `max_elements ≥ max_size / 2 MiB`.

**M5. Transfers.** Original: stop the heal loop, label shed. Correction: restore live transfers ingestion (root cause of the 08-21 stop not established this pass — it is not a code flag; investigate the parser/writer path), keep the healer, apply the 60-day TTL now, and size the hot volume for ~90 GiB of transfers.

**M6. Re-heat (NEW, time-boxed).** `ALTER TABLE pulse.trades MOVE PARTITION 'YYYYMMDD' TO VOLUME 'default'` for partitions ≥ 20260801 (~45 GiB, one at a time, watching free space and merge queue), only if executed this week; value decays as they cross 60 d.

**M7. Writer batching (NEW).** `CH_WRITER_MAX_BATCH_AGE_MS=5000`. Evidence §G. Impact: −80% parts and merges.

**M8. Sort key (NEW, the architecture).** Rebuild `pulse.trades` as `ORDER BY (mint, slot, signature, event_index)` via copy-and-exchange (procedure exists as migration record 0048 on the earlier audit's branch). Preconditions: M1–M7 soaked; backups deployed; scratch-table proof that `EXCHANGE TABLES` re-points MV dependencies on this binary; `EXPLAIN` of the catch-up query on the new key with an `idx_slot minmax` index; dedup-key equivalence holds (a `(signature, event_index)` pair determines `slot` and `mint`). Rollback: `EXCHANGE` back; keep the old table 7 days.

**M9. Objective and SLOs.** Replace "Blob < 10 GiB/day" as the primary target with the set in §O.

**M10. Lane hygiene (NEW).** Give `pro_trader_reconciler`, the KOL sweep and `internal_ai` reads lane settings; fix or bound the 28-day classifier (10/10 failures); set `cancel_http_readonly_queries_on_client_close=1` on both lanes; give the ops MCP read user a profile that bypasses cache admission (the ad-hoc pollution case).

---

## N. Implementation sequence

| Phase | Changes | Restart? | Gate to proceed | Rollback |
|---|---|---|---|---|
| **0 — Durability and hygiene (this week)** | Deploy backup sidecar + `ch-backups` + secret; Blob soft delete 14 d (`az`); `ALTER … transfers … 60 DAY`; dashboard: Blob bytes/GETs **by normalized shape and by mint-age bucket**, timeouts by shape, admission vs eviction, parts/day, node read IOPS | one (sidecar) | one verified remote backup; both TTLs 60 | sidecar removable; TTL is metadata |
| **1 — Stop the bleeding (indexer deploys)** | M2 backoff + size gate + legacy-wave rate limit; M3 fee-free counters; M7 batching; M10 cancel-on-close and lane settings; M6 re-heat of ≥ 20260801 if still inside the window | no | Code 159/day < 300; Blob < 1 TB/day; parts/day −70%; cohort settle latency unchanged or better | env/flag reverts; `MOVE PARTITION` back to cold |
| **2 — Rollup and floors (indexer deploys)** | rollup-zero `shadow` (age-bucketed) → `on` with re-probe; display floors on the full-history roll-up; fee-gate repair (M3 part 2), ATH summary flip | no | shadow disagreement < 0.1% **per age bucket** over 3 days; SSD cache-read bytes −50%; `fee_model_current=1` | flag `off`; env revert |
| **3 — Sort key (change window)** | M8 re-sort; drop `idx_mint`; keep `idx_trader` | no restart, one exchange | per-mint EXPLAIN reads only the mint's granules; Blob < 100 GiB/day; SSD reads −80% | `EXCHANGE` back |
| **4 — Re-derive sizing** | cache `max_size` from measured touched set (≤ 95 GiB on P20); per-shape admission; write-through only if first-touch bytes are measured > 5 GiB/day; P30 only on a §E trigger | one | — | manifest revert |

No step in this sequence makes the system worse than today; the two document steps that would (stop the healer, 150 GiB) are removed.

---

## O. Validation plan

Baseline (2026-09-16, 24 h): Blob 4.81 TB / 3.40 M GETs; Code 159 = 2,708; bundle-scan Blob 3.83 TiB (failed 2.85); counters Blob 421 GiB; cache reads ~7.5–11 TiB/day; parts/day 86.6 k per MV-chained table; merge writes 133 GiB/day; node read IOPS 5-min peaks 2–6.2 k; classifier 10/10 failed; cohort rows rule-v2 375 k.

Minimum metric set that proves success (all must move together; any one alone can improve while the system worsens):

| Metric | Source | Target after Phase 1 | after Phase 3 |
|---|---|---|---|
| Code 159 per day, by shape | query_log | < 300 | < 50 |
| Blob bytes and GETs per day, by shape **and by mint-age bucket** | query_log ⋈ creates/mint_daily | < 1 TB | < 100 GiB |
| SSD bytes read per day (cache + local) | Prometheus cache counters + node-exporter | −30% | −80% |
| Node read IOPS p95 (5-min) | node-exporter | < 3,000 | < 1,500 |
| Background lane p99 duration | query_log | < 15 s | < 2 s |
| Cohort settle latency (rule-v2 rows/day, unsettled visible cards) | `pulse.cohorts`, registry gauge | rising | — |
| Parts created/day, merge writes/day | part_log | −70% | — |
| Cache admission vs eviction | Prometheus | eviction ≈ admission ≈ small (< 5 GB/day) | — |
| Interactive p50/p99 | query_log | unchanged | improved |
| Backups | `up{endpoint="backup-metrics"}`, last success age | 1, ≤ 1 h | — |
| Free space | `DiskAvailable_default` | ≥ 100 GiB | ≥ 100 GiB |

A falling Blob line with rising Code 159 or rising SSD IOPS is a regression, not a win.

---

## P. Rollback plan

| Trigger | Action |
|---|---|
| Cohort settle latency worsens after M2 (more visible cards without bundler %) | raise the size-gate threshold; keep the backoff (it cannot make settlement worse than a 100%-failing retry loop) |
| Rollup shadow disagreement ≥ 0.1% in any age bucket | stay in `shadow`; do not flip `on` |
| Counters from the fee-free tier disagree with raw on a 20-mint sample | revert M3 part 1; keep the gate repair on its own schedule |
| Free space < 100 GiB during re-heat | stop; `MOVE PARTITION … TO VOLUME 'cold'` for the last moved partition |
| Parts per partition > 100 on hot after batching change | revert env (not expected; batching reduces parts) |
| Re-sort: MV targets stop receiving rows after `EXCHANGE` | `EXCHANGE` back immediately; delta rows are in both tables |
| Re-sort: catch-up query full-scans | add `idx_slot` minmax before the swap; verify by EXPLAIN |
| Backups: restore test fails | do not proceed to Phase 3 |

---

## Q. Final verdict

**REQUIRES REDESIGN.**

The document is right about the storage primitives, right about durability being the P0, right that ClickHouse-native mechanisms suffice, and right that query shape matters more than storage configuration. It is wrong about *which* query shape, wrong about *why* those shapes read Blob (real cold data for old mints, not the false-positive floor for young ones), wrong about what the cache is doing and what a bigger one would do, wrong about the hot-volume capacity model, wrong about the transfers situation, and it optimises a quantity (Blob bytes on a Hot-tier account) whose cost is about $45/month while the workload's actual costs (24 query-hours/day of timed-out scans, unsettled cohorts, a saturated read path, 86 k parts/day per table) go unaddressed.

The corrected architecture keeps everything the document keeps, removes its two harmful steps, replaces its attribution with the measured one, and adds the one structural change it forbade. The simplest, safest, highest-performance architecture the evidence justifies is: **the existing hot/cold tiering and native cache, unchanged in size; a writer that flushes every 5 s; background readers that back off on failure, ask the rollups first, and never retry an un-finishable scan; and a `pulse.trades` whose sort key matches the 95% of reads that are per-mint.**

---

### What the existing proposal gets right (with evidence)

- Storage policy semantics on 24.8 (`perform_ttl_move_on_insert`, `prefer_not_to_merge`, `move_factor`): VERIFIED against `system.storage_policies` and source.
- Write-through inertness and the exact AND in `CachedObjectStorage.cpp`; `keep_free_space_size_ratio` semantics; the two `FileCacheSettings.cpp` parser bugs; SLRU split; per-priority size metric: all SUPPORTED BY CLICKHOUSE SOURCE.
- No backups, soft delete off, versioning off: VERIFIED.
- transfers TTL half-applied; the order-of-change rule for `CH_TRADES_HOT_DAYS`: VERIFIED.
- The false-positive floor mechanism and its part/granule counts: REPRODUCED.
- Failing queries dominate Blob bytes: VERIFIED (73%).
- The durable-probe-never-floored boundary is structurally enforced: VERIFIED.
- Rejecting a custom residency manager, controllers, directory mounts, `cache_hits_threshold=1` by default, full object-storage MergeTree: agreed.
- SLRU keeps the re-read set resident under scan pressure: VERIFIED (median 5,396 hits, 0-hit bytes negligible, three ad-hoc scans of 18–48 GB this week did not measurably move interactive Blob reads).

### What the existing proposal gets wrong (with evidence)

- Baseline stale by 7× (§C #21); attribution S1 incorrect (§C #23–24, #27–28); reduction model §10 therefore unfounded.
- Objective mis-specified: Hot tier verified; Blob bytes are not the cost (§A.4).
- 150 GiB cache: unsupported by any measured benefit and unsafe with transfers at 60 d (§E).
- Capacity model omits ~85 GiB of transfers (§C #36).
- "Stop the heal loop" would stop the only writer of `pulse.transfers` (§H.3).
- R6 rejection: 77 GiB stranded parts produce ~1.85 TB/day of reads (§E).
- Floors and rollup-zero mislabelled as Blob levers; they are SSD/latency levers (§F items 4–5).
- Write path ignored: 1 s flush, 86 k parts/day per MV-chained table, ~133 GiB/day of merge writes (§G).
- Lane-blind heavy readers and a 100%-failing classifier not inventoried (§D).
- Rollup-zero `on` lacks a re-probe and an age-bucketed shadow (§H.1).
- Rejecting the sort-key change removes the only fix whose cost does not grow with the table (§J).
- "No step after which the system is worse than today" is false for two steps (§C #42).

### Assumptions that remain

- E4ps_v6 host-cache size and hit rate (not exported); the disk-vs-VM IOPS discrepancy is attributed to it by INFERENCE.
- Root cause of the 2026-08-21 stop of live transfers ingestion (not established this pass).
- The exact Blob share of first-touch reads after the re-sort (ESTIMATE: first touch of old mints somebody opens; tens of GiB/day).
- `EXCHANGE TABLES` re-pointing MV dependencies on this binary (must be proven on scratch objects before Phase 3).

### Measurements that must continue permanently

Blob bytes/GETs by shape and by mint-age bucket; Code 159 by shape; cache admission vs eviction; SSD read bytes and IOPS; parts/day and merge writes/day; backup age; free space; cohort settle latency; rollup shadow disagreement by age bucket (while the flag exists).

---

### Appendix — evidence index (this pass)

**Live ClickHouse (ops MCP read token, 2026-09-16 14:04–14:20Z):** `version()` 24.8.14.39, uptime 21.3 d; `system.storage_policies`; `system.disks`; `system.parts` by table/disk/partition/band; `system.tables` DDL for trades, transfers, mint_daily(_mv), coverage, creates, trader_pnl_daily, candles_1s; `system.filesystem_cache` ⋈ `system.remote_data_paths` by file and by column; `system.query_log` 7 days: by day/type, by lane, by `normalized_query_hash`, by mint-age bucket (⋈ `pulse.creates`, ⋈ `pulse.mint_daily`), retry distribution per mint, exception codes, classifier runs; `system.part_log` 3 days by table/event; `system.settings` for the read user; `EXPLAIN indexes=1` on a 2-hour-old mint and on the day-verify shape; `pulse.transfers` partition 20260821 row/uniq/ingest_time; `pulse.cohorts` by `anchored`.

**Prometheus:** `ReadBufferFromAzureBytes` / `AzureGetObject` 24 h and 14-day daily series; cache counters (`CachedReadBuffer*`, `FilesystemCacheEvicted*`, `CachedWriteBufferCacheWriteBytes`=0); `FilesystemCacheSize/Elements`; `DiskUsed/Available/Total_default`; `MemoryTracking`; `MaxPartCountForPartition`; `FailedSelectQuery`; `st_indexer_ch_rows_total{table="transfers"}`; `st_indexer_coverage_probe_backoff_total`; `kube_pod_start_time`; node-exporter disk read/write bytes and reads-completed for `aks-chpool*`; container CPU for `clickhouse-0`; `ReadBufferFromAzureMicroseconds`, `RequestsErrors`, `AZURE_BLOB_STORAGE_ERROR`.

**Azure:** `az storage account show` (accessTier Hot); `blob-service-properties` (soft delete disabled, versioning null); Cost Management by service (Storage $249 MTD, Bandwidth $315 MTD).

**Repository (`origin/main` and the working tree):** `k8s/frankfurt/data/clickhouse.yaml` storage/cache config and backup sidecar; `k8s/frankfurt/apps/st-indexerd.yaml` env; `migrations/clickhouse/0022, 0036, 0040`; `crates/st-indexer/src/mint_daily.rs` (zero → None, `admits`, `FEE_MODEL_MIN_CUTOVER`); `trade_backfill.rs` (lanes, `coverage_gated/durable/for_scheduling`, `probe_admission`); `cohort_backfill.rs` (`ch_bundle_blocks_sql`, `reconstruct_cohort`, `RECHECK`, `rule_v2`); `persistence/clickhouse.rs` (`DEFAULT_MAX_BATCH_AGE_MS`, `trade_insert_options`); `terminal/traders.rs`; `pro_trader_reconciler.rs`; `k8s/frankfurt/monitoring/monitoring-alerts.yaml`; the full runtime query inventory (sub-agent pass, 95 tool calls).

**ClickHouse source `v24.8.14.39-lts` (sparse checkout):** `src/Disks/ObjectStorages/Cached/CachedObjectStorage.cpp:89-97`; `src/Core/Settings.h:790-793`; `src/Storages/MergeTree/MergeTreeData.cpp:7847, 5137, 7863`; `src/Storages/MergeTree/MergeTreePartsMover.cpp:218-277`; `src/Interpreters/Cache/FileCacheSettings.cpp:35-90`; `FileCache.cpp:92, 1496`; `SLRUFileCachePriority.cpp:29-40`; `IFileCachePriority.cpp:21`; `src/Disks/IO/CachedOnDiskReadBufferFromFile.cpp:131, 290-299`.

**Related documents:** `docs/architecture/clickhouse-workload-audit-2026-09-16.md` (earlier audit, same day; compatible structural conclusion; this review adds the age split, retry concentration, transfers correction and capacity-model correction); `architect/clickhouse-storage-architecture-adjudication.md` (2026-09-05 ruling that the reviewed document superseded).

*End. No production change was made.*
