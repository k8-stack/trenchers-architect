# Independent ClickHouse storage & data-shape re-measurement — prod `clickhouse-0`

Method: every number below was measured live on 2026-09-30 through the read-only ops MCP `ch_query` (user `ops_mcp_ro`, readonly=2), one query at a time. The SQL is given verbatim; `ts` is `now()` at the start of the query (server clock, UTC). Numbers from the prior audit (`architect/clickhouse-deep-audit-and-redesign-2026-09-30.md` §B/C/E and `evidence/clickhouse-2026-09-30/ch-forensics.md`) are quoted ONLY in Part 5 (verify/refute) and were not copied elsewhere. Things that could not be measured are marked UNKNOWN with the reason.

Rules respected: SELECT/EXPLAIN only, no whole-table scans of `pulse.trades` without a day partition bound (all row-level trades queries are bounded to `toYYYYMMDD(block_time)` partitions), metadata from `system.parts`/`system.columns` otherwise.

---

## PART 1 — Cluster & server

### 1.1 Identity (ts 2026-09-30 14:00:58)
```sql
SELECT now() AS ts, version() AS v, uptime() AS uptime_s, hostName() AS host, formatReadableTimeDelta(uptime()) AS up
```
- version **24.8.14.39**, host `clickhouse-0`, uptime **3,049,293 s = 35.29 d** (started ~2026-08-26 03:06 UTC).

### 1.2 Server settings (ts 2026-09-30 14:01)
```sql
SELECT name, value, changed FROM system.server_settings WHERE name IN ('max_server_memory_usage','max_server_memory_usage_to_ram_ratio','mark_cache_size','mark_cache_policy','uncompressed_cache_size','index_mark_cache_size','background_pool_size','background_merges_mutations_concurrency_ratio','background_move_pool_size','background_fetches_pool_size','background_schedule_pool_size','background_common_pool_size','max_concurrent_queries','max_concurrent_insert_queries','max_concurrent_select_queries','max_connections','merges_mutations_memory_usage_soft_limit','merges_mutations_memory_usage_to_ram_ratio','max_table_size_to_drop','max_partition_size_to_drop','concurrent_threads_soft_limit_num','concurrent_threads_soft_limit_ratio_to_cores','cgroups_memory_usage_observer_wait_time','cgroup_memory_watcher_hard_limit_ratio','cgroup_memory_watcher_soft_limit_ratio','max_open_files','background_buffer_flush_schedule_pool_size','async_insert_threads','max_backups_io_thread_pool_size','total_memory_profiler_step','page_cache_size') ORDER BY name
```
| setting | value | changed from default |
|---|---|---|
| max_server_memory_usage | 20,000,000,000 B = **18.63 GiB** | yes |
| max_server_memory_usage_to_ram_ratio | 0.9 | yes |
| mark_cache_size | 2,147,483,648 = **2 GiB** (policy SLRU) | yes |
| uncompressed_cache_size | 8,589,934,592 = **8 GiB configured** (but see 1.3: 0 bytes in use, `use_uncompressed_cache` is off per-query) | yes |
| index_mark_cache_size | 5 GiB (default) | no |
| background_pool_size | **16** (default) ; merges_mutations_concurrency_ratio 2 → 32 merge/mutation slots (see 1.3 `BackgroundMergesAndMutationsPoolSize`) | no |
| background_move_pool_size | 8 ; background_common_pool_size 8 ; fetches 16 ; schedule 512 | no |
| merges_mutations_memory_usage_soft_limit | 0 → derived from ratio 0.5 of RAM | no |
| max_concurrent_queries | **1000** | yes |
| max_concurrent_insert_queries / select | 0 / 0 (unlimited) | no |
| max_connections | 4096 | yes |
| concurrent_threads_soft_limit_ratio_to_cores | 2 (num=0) | yes |
| cgroup_memory_watcher soft/hard ratio | 0.9 / 0.95, observer 15 s | no |
| max_table_size_to_drop / max_partition_size_to_drop | 50 GB / 50 GB | no |
| page_cache_size | 0 | no |

### 1.3 Asynchronous metrics (ts 2026-09-30 14:01)
```sql
SELECT metric, value FROM system.asynchronous_metrics WHERE metric IN ('MarkCacheBytes','MarkCacheFiles','UncompressedCacheBytes','UncompressedCacheCells','IndexMarkCacheBytes','IndexMarkCacheFiles','FilesystemCacheBytes','FilesystemCacheFiles','FilesystemCacheSize','MemoryResident','MemoryVirtual','OSMemoryTotal','OSMemoryAvailable','OSMemoryFreeWithoutCached','OSMemoryCached','MemoryCode','MemoryShared','TotalPartsOfMergeTreeTables','NumberOfTables','NumberOfDatabases','MaxPartCountForPartition','LoadAverage1','LoadAverage15','Uptime','jemalloc.resident','jemalloc.allocated','DiskUsed_default','DiskTotal_default','DiskAvailable_default','DiskUnreserved_default','DiskUsed_blob','DiskTotal_blob','NumberOfDetachedParts','NumberOfDetachedByUserParts','OSProcessesRunning','TotalPrimaryKeyBytesInMemory','TotalPrimaryKeyBytesInMemoryAllocated','MMapCacheCells','BlockActiveTime_sdb','BlockReadBytes_sdb','BlockWriteBytes_sdb','OSCPUVirtualTimeMicroseconds') ORDER BY metric
```
| metric | value |
|---|---|
| MarkCacheBytes / MarkCacheFiles | **2,147,483,480 B (= 100.0 % of the 2 GiB cap) / 7,066,250 files** |
| IndexMarkCacheBytes / Files | 537 MB / 2,394,824 files (skip-index marks; 5 GiB cap, not full) |
| UncompressedCacheBytes / Cells | 0 / 0 (cache configured 8 GiB but unused) |
| FilesystemCacheBytes / Files | 48,281,833,299 B = 44.97 GiB / 13,695 files |
| MemoryResident / jemalloc.resident / allocated | 5.44 GiB / 5.48 GiB / 3.87 GiB |
| OSMemoryTotal / Cached / FreeWithoutCached / Available | 31.28 GiB / 21.96 GiB / 0.49 GiB / 24.02 GiB |
| TotalPartsOfMergeTreeTables | 7,067 |
| MaxPartCountForPartition | **320** |
| NumberOfDetachedParts | **1,144** (by user: 0) |
| NumberOfTables / Databases | 250 / 10 |
| TotalPrimaryKeyBytesInMemory | 23.2 MiB |
| DiskTotal_default / Used / Available | 503.65 GiB / 252.24 GiB (50.1 %) / 251.4 GiB |
| DiskUsed_blob / DiskTotal_blob | not emitted for object-storage disks (UNKNOWN from this metric; see system.disks and system.parts sums) |
| LoadAverage1 / 15 | 1.58 / 1.93 |
| BlockActiveTime_sdb / BlockReadBytes_sdb | 0.001 / 298.8 MB (per-interval sample; Prometheus is the right source for disk busy) |

### 1.4 Disks, policies, topology (ts 2026-09-30 14:01)
```sql
SELECT name, path, type, object_storage_type, metadata_type, formatReadableSize(total_space) AS total, formatReadableSize(free_space) AS free, formatReadableSize(unreserved_space) AS unreserved, formatReadableSize(keep_free_space) AS keep_free, is_encrypted, is_read_only, is_write_once, is_remote, is_broken, cache_path FROM system.disks
```
| disk | path | type | total | free | keep_free | cache_path |
|---|---|---|---|---|---|---|
| default | /var/lib/clickhouse/ | Local | 503.65 GiB | 251.41 GiB (49.9 %) | 0 B | |
| blob | /var/lib/clickhouse/disks/blob/ | ObjectStorage / Azure / metadata Local | 16 EiB (virtual) | 16 EiB | 0 | (none) |
| blob_cached | /var/lib/clickhouse/disks/blob/ | ObjectStorage / Azure (cache wrapper) | 16 EiB | 16 EiB | 0 | /var/lib/clickhouse/blob_cache/ |

```sql
SELECT policy_name, volume_name, volume_priority, disks, volume_type, max_data_part_size, move_factor, prefer_not_to_merge, perform_ttl_move_on_insert, load_balancing FROM system.storage_policies
```
| policy | volume (prio) | disks | max_data_part_size | move_factor | prefer_not_to_merge | perform_ttl_move_on_insert |
|---|---|---|---|---|---|---|
| default | default (1) | [default] | 0 | 0 | 0 | 1 |
| hot_cold | default (1) | [default] | 0 | **0.1** | 0 | 1 |
| hot_cold | cold (2) | **[blob]** (policy names the raw `blob` disk, not `blob_cached`; parts report `disk_name = 'blob'` while the file cache `blob_cached` is nevertheless 44.97 GiB full, so the cache is layered under `blob` in storage.xml; exact XML not readable via SQL) | 0 | 0.1 | **1** | **0** |

```sql
SELECT * FROM system.filesystem_cache_settings
```
- cache `blob_cached`: max_size **45.0 GiB** (48,318,382,080 B), current 44.97 GiB (99.9 % full), max_elements 1,000,000 / current 13,695, max_file_segment_size 32 MiB, boundary_alignment 4 MiB, **cache_on_write_operations = 1**, cache_hits_threshold 0, background_download_threads 0, enable_bypass_cache_threshold 0.

```sql
SELECT (SELECT count() FROM system.macros) AS macros, (SELECT count() FROM system.clusters) AS clusters, (SELECT count() FROM system.replicas) AS replicas, (SELECT count() FROM system.tables WHERE engine LIKE 'Replicated%' OR engine = 'Distributed') AS replicated_or_distributed_tables, (SELECT count() FROM system.tables WHERE database IN ('pulse','ops')) AS pulse_ops_objects, (SELECT count() FROM system.merges) AS merges_now, (SELECT count() FROM system.mutations WHERE NOT is_done) AS mutations_pending
```
- macros 0; clusters 1 (`default` = localhost:9000, 1 shard, 1 replica, is_local); **system.replicas 0 rows; 0 Replicated*/Distributed tables**; pulse+ops objects **81**; merges running at sample 0; mutations pending 0.
- Keeper: `system.metrics` ZooKeeperSession = 0, ZooKeeperRequest = 0, ZooKeeperWatch = 0, ReadonlyReplica = 0. `SELECT count() FROM system.zookeeper WHERE path='/'` returned a transport 503/EOF (the server throws "no ZooKeeper" for that query, the proxy surfaces it as 503). `system.zookeeper_connection` twice hit the proxy "endpoint not found" flake (see 1.8 retry). Conclusion: **no Keeper configured** (consistent with 0 replicas and 0 sessions).

### 1.5 Query-level settings as seen by this session (ts 2026-09-30 14:02)
```sql
SELECT name, value, changed FROM system.settings WHERE name IN ('cancel_http_readonly_queries_on_client_close','deduplicate_blocks_in_dependent_materialized_views','insert_deduplicate','async_insert','use_uncompressed_cache','max_threads','max_execution_time','max_memory_usage','max_memory_usage_for_user','max_concurrent_queries_for_user','readonly','use_query_cache','enable_filesystem_cache','read_from_filesystem_cache_if_exists_otherwise_bypass_cache','filesystem_cache_max_download_size','skip_download_if_exceeds_query_cache','max_rows_to_read','max_bytes_to_read','optimize_on_insert','do_not_merge_across_partitions_select_final','lightweight_deletes_sync','mutations_sync','max_partitions_per_insert_block','throw_on_max_partitions_per_insert_block','max_insert_threads','min_insert_block_size_rows','min_insert_block_size_bytes','parallel_view_processing','materialized_views_ignore_errors','allow_experimental_lightweight_delete','use_skip_indexes','force_index_by_date','force_primary_key','max_partitions_to_read','allow_experimental_analyzer','enable_analyzer') ORDER BY name
```
(the MCP session runs as `ops_mcp_ro` with the `default` profile + readonly=2 CONST; the proxy adds max_execution_time=30)
- `cancel_http_readonly_queries_on_client_close` = **0** (default, unchanged) — VERIFIED.
- `deduplicate_blocks_in_dependent_materialized_views` = **0** — VERIFIED. `insert_deduplicate` = 1 (only matters with a non-zero table-level `non_replicated_deduplication_window`).
- `async_insert` 0; `use_uncompressed_cache` 0 (hence the 8 GiB uncompressed cache is idle); `use_query_cache` 0; `enable_analyzer` 1; `max_threads` auto(4); `parallel_view_processing` 0 (the 3 MVs on trades + 2 chained on candles_1s run sequentially per insert); `optimize_on_insert` 1; `max_partitions_per_insert_block` 100 (throw); `lightweight_deletes_sync` 2; `mutations_sync` 0 (default; the app overrides per statement).
- default profile: max_memory_usage 4 GB (max 4.5 GB), max_memory_usage_for_user 12 GB, max_concurrent_queries_for_user 56 (max 56), max_execution_time 600 (max 1800), external group-by/sort 2 GB, tmp 8 GiB/query 16 GiB/user, log_query_threads 0. max_rows_to_read / max_bytes_to_read **0 = unlimited** on the default profile.

### 1.6 Profiles and users (ts 2026-09-30 14:02)
```sql
SELECT profile_name, user_name, index, setting_name, value, min, max, writability, inherit_profile FROM system.settings_profile_elements ORDER BY profile_name, user_name, index
```
71 elements. Summary:
| profile | priority | max_execution_time | max_rows_to_read | max_bytes_to_read | max_memory_usage | for_user | max_concurrent_for_user | max_threads | other |
|---|---|---|---|---|---|---|---|---|---|
| default | - | 600 (max 1800) | 0 | 0 | 4 GB (max 4.5 GB) | 12 GB | 56 (1..56) | auto | ext agg/sort 2 GB |
| st_interactive | 1 (CONST... read_overflow_mode CONST) | 30 (1..30) | 40 M (1..40 M) | 2 GiB (1..2 GiB) | 1.5 GB (max 1.5 GB) | 6 GB | 24 (1..24) | auto | ext 750 MB, read_overflow throw |
| st_background | 10 (CONST) | 300 (1..300) | 120 M | 8 GiB | 400 MB | 1.5 GB | 4 (1..4) | 1 (1..1) | read_from_fs_cache_if_exists_otherwise_bypass 1, fs_cache_max_download 1 GiB, skip_download_if_exceeds_query_cache 1, ext 200 MB |
| readonly | | | | | | | | | readonly=1 |
| user ops_mcp_ro | | | | | | | | | readonly=2 CONST |
| user trenchers | | | | | | | | | inherits `default` only (no per-user limits) |

```sql
SELECT name, auth_type, host_ip, host_names, default_roles_all, default_database, grantees_any FROM system.users
```
- 2 users: `trenchers` (**plaintext_password**, host ::/0, all roles) and `ops_mcp_ro` (sha256_password, ::/0). No other users; no host restriction.

### 1.7 Cumulative events since start (35.29 d) and current metrics (ts 2026-09-30 14:02)
```sql
SELECT metric, value FROM system.metrics WHERE metric IN ('BackgroundMergesAndMutationsPoolSize','BackgroundMergesAndMutationsPoolTask','BackgroundMovePoolSize','BackgroundMovePoolTask','BackgroundCommonPoolSize','BackgroundCommonPoolTask','Merge','Move','PartMutation','Query','TCPConnection','HTTPConnection','MemoryTracking','PartsActive','PartsOutdated','PartsCompact','PartsWide','PartsInMemory','PartsDeleting','PartsDeleteOnDestroy','PartsPreActive','PartsTemporary','FilesystemCacheSize','FilesystemCacheElements','FilesystemCacheDownloadQueueElements','DelayedInserts','ReadonlyReplica','ZooKeeperSession','ZooKeeperRequest','ZooKeeperWatch','DistributedSend','MergesMutationsMemoryTracking','MMappedFiles','MMappedFileBytes','QueryThread','OpenFileForRead','OpenFileForWrite','ReplicatedFetch','ReplicatedSend','StorageBufferRows','AsynchronousInsertQueueSize','TotalTemporaryFiles') ORDER BY metric
```
- **BackgroundMergesAndMutationsPoolSize 64** (server_settings shows background_pool_size=16 "unchanged" and ratio 2, which would give 32; the live pool is 64, so the effective config differs from what `system.server_settings` reports — Move pool 16 vs setting 8, Common pool 16 vs setting 8: everything is exactly 2x. Reason UNKNOWN from SQL; likely `<merge_tree>`/config.d override not reflected in server_settings). Tasks running at sample: 0 merges, 0 moves, 0 mutations.
- MemoryTracking 5.33 GiB; PartsActive **7,225**, PartsOutdated **4,757**, PartsCompact 10,413, PartsWide 1,569; HTTPConnection 7, TCPConnection 0; DelayedInserts 0; FilesystemCacheSize 44.97 GiB / 13,695 elements.

```sql
SELECT event, value FROM system.events WHERE event IN (... 90 names ...) ORDER BY event
```
(list of names in the query: Query, SelectQuery, InsertQuery, FailedQuery, FailedSelectQuery, FailedInsertQuery, SelectedParts, SelectedMarks, SelectedRows, SelectedBytes, InsertedRows, InsertedBytes, InsertedCompactParts, InsertedWideParts, MergedRows, MergedUncompressedBytes, Merge, MutationTotalParts, MutationUntouchedParts, MutationTotalMilliseconds, MutationExecuteMilliseconds, QueryMemoryLimitExceeded, OSReadBytes, OSWriteBytes, ReadBufferFromAzureBytes, AzureGetObject, AzureUpload, AzureDeleteObjects, CachedReadBufferReadFromCacheBytes, CachedReadBufferReadFromSourceBytes, CachedReadBufferCacheWriteBytes, FilesystemCacheEvictedBytes, FilesystemCacheEvictedFileSegments, MarkCacheHits, MarkCacheMisses, DuplicatedInsertedBlocks, RejectedInserts, ExternalAggregationWritePart, OverflowThrow, OverflowBreak, ThreadPoolReaderPageCacheHit/Miss(+Bytes), UncompressedCacheHits/Misses, MergeTreeDataWriterRows/CompressedBytes/Blocks, DiskReadElapsedMicroseconds, DiskWriteElapsedMicroseconds, SynchronousReadWaitMicroseconds, RealTimeMicroseconds, UserTimeMicroseconds, SystemTimeMicroseconds, ...)

| event (cumulative, 35.29 d) | value | per day |
|---|---|---|
| Query / SelectQuery / InsertQuery | 61.09 M / 49.00 M / 12.03 M | 1.73 M / 1.39 M / 341 k |
| FailedQuery / FailedSelect / FailedInsert | 116,458 / 110,059 / 6,362 | 3.3 k / 3.1 k / 180 |
| SelectedRows / SelectedBytes | 46.61 T rows / 3.153 PB | 1.32 T rows / 89.3 TB |
| SelectedParts / SelectedMarks / SelectedRanges | 1.024 G / 8.008 G / 1.833 G | 29.0 M / 227 M / 51.9 M |
| InsertedRows / InsertedBytes | 10.73 G / 2.326 TB | 304 M / 65.9 GB |
| InsertedCompactParts / InsertedWideParts | 28,379,702 / 4,888 | **804 k / 138** |
| MergeTreeDataWriterBlocks / BlocksAlreadySorted | 28.38 M / 7.80 M | 27.5 % of insert blocks arrive pre-sorted |
| Merge / MergedRows / MergedUncompressedBytes | 14.70 M / 736.6 G rows / 57.74 TB | 416 k merges / 20.9 G rows / 1.64 TB uncompressed per day |
| MergeTreeDataWriterCompressedBytes | 638.9 GB | 18.1 GB/day compressed written by inserts |
| MutationTotalParts / MutationUntouchedParts | 1,144,392 / 1,121,012 | **98.0 % of mutation part-visits touch nothing** |
| MutationTotalMilliseconds / ExecuteMilliseconds | 16,893 s / 13,074 s | 479 s / 370 s per day |
| QueryMemoryLimitExceeded | 3,087 | 87.5/day |
| OverflowThrow / OverflowBreak | 115,327 / 142,426 | 3.3 k / 4.0 k per day |
| OSReadBytes / OSWriteBytes | 302.29 TB / 19.40 TB | **8.57 TB read / 550 GB written per day** |
| ReadBufferFromAzureBytes = CachedReadBufferReadFromSourceBytes | 75.65 TB | 2.14 TB/day from Azure |
| CachedReadBufferReadFromCacheBytes | 323.99 TB | 9.18 TB/day from the 45 GiB cache (cache hit by bytes 81.1 % lifetime) |
| CachedReadBufferCacheWriteBytes / FilesystemCacheEvictedBytes | 417.28 GB / 417.28 GB | cache churns 11.8 GB/day; evicted == written (steady-state full) |
| AzureGetObject / AzureUpload / AzureDeleteObjects | 60,689,754 / 11,270 / **1** | 1.72 M GETs/day; 319 uploads/day (TTL moves) |
| MarkCacheHits / MarkCacheMisses | 5.143 G / 11.67 M | miss rate 0.23 % |
| ThreadPoolReaderPageCacheHitBytes / MissBytes | 662.5 TB / 239.9 TB | OS page-cache hit by bytes 73.4 % for local reads |
| UncompressedCacheHits / Misses | 7.26 M / 5.118 G | cache effectively off (0.14 % hit) |
| DiskReadElapsed / DiskWriteElapsed | 4,523,341 s / 21,109 s | 128,170 s/day = **1.48 disk-seconds per wall second waiting on reads** |
| SynchronousReadWaitMicroseconds | 1,359,104 s | 38.5 k s/day |
| RealTime / UserTime / SystemTime | 26.75 M s / 2.489 M s / 0.996 M s | CPU 98.8 k s/day = 1.14 cores busy avg |
| ExternalAggregationWritePart | 19,507 | spills to disk 553/day |
| DuplicatedInsertedBlocks / RejectedInserts | 38 / 3 | block-level dedup practically never fires |
| ExternalProcessingCompressedBytesTotal | 939 GB | |

### 1.8 Errors since start (ts 2026-09-30 14:03)
```sql
SELECT name, code, value AS count_since_start, last_error_time, remote FROM system.errors ORDER BY value DESC LIMIT 25
```
| code | name | count | last |
|---|---|---|---|
| 159 | TIMEOUT_EXCEEDED | 73,420 | 14:02:45 (live) |
| 307 | TOO_MANY_BYTES | 23,676 | 12:50 |
| 158 | TOO_MANY_ROWS | 18,231 | 13:35 |
| 27 | CANNOT_PARSE_INPUT_ASSERTION_FAILED | 9,073 | 14:00:36 (live, ~257/day) |
| 164 | READONLY | 8,517 | 14:03 (live) |
| 209 | SOCKET_TIMEOUT | 7,122 | 09-25 |
| 452 | SETTING_CONSTRAINT_VIOLATION | 6,353 | 09-23 |
| 210 | NETWORK_ERROR | 5,429 | 13:58 |
| 241 | MEMORY_LIMIT_EXCEEDED | 3,087 | 09-29 20:41 |
| 47 / 184 / 396 / 394 / 236 | UNKNOWN_IDENTIFIER 459 / ILLEGAL_AGGREGATION 279 / TOO_MANY_ROWS_OR_BYTES 175 / QUERY_WAS_CANCELLED 130 / ABORTED 114 | | |
| 202 | TOO_MANY_SIMULTANEOUS_QUERIES | 7 | 08-31 |

### 1.9 system log tables (ts 2026-09-30 14:03)
```sql
SELECT database, table, engine, formatReadableSize(sum(bytes_on_disk)) AS on_disk, sum(bytes_on_disk) AS bytes, sum(rows) AS rows, count() AS parts FROM system.parts WHERE database = 'system' AND active GROUP BY database, table, engine ORDER BY bytes DESC
```
```sql
SELECT name, engine, partition_key, sorting_key, engine_full FROM system.tables WHERE database = 'system' AND engine LIKE '%MergeTree%' ORDER BY name
```
| table | on disk | rows | parts | TTL (engine_full) |
|---|---|---|---|---|
| query_log | **6.95 GiB** | 24,356,979 | 19 | event_date + 7 d |
| processors_profile_log | 2.88 GiB | 152,393,782 | 11 | 3 d |
| part_log | 1.07 GiB | 12,403,363 | 13 | 7 d |
| trace_log | 468 MiB | 14.6 M | 9 | 3 d |
| metric_log | 127 MiB | 223 k | 10 | 3 d |
| query_views_log | 99 MiB | 793 k | 10 | 3 d |
| asynchronous_metric_log | 37 MiB | 52.2 M | 7 | 3 d |
| text_log | 16 MiB | 73 k | 4 | 3 d |
| error_log | 465 KiB | 378 k | 9 | none (error_log_0 has 3 d) |
| total system.* | **11.58 GiB** | | | orphan `*_0` tables (query_log_0, part_log_0, trace_log_0, error_log_0) exist from a TTL change = schema-rotated old copies, 0 active parts |
- 13 more system log tables (asynchronous_insert_log, backup_log, blob_storage_log 30 d TTL, crash_log, opentelemetry_span_log, query_thread_log, s3queue_log) hold no active parts.

---

## PART 2 — Every table in `pulse` and `ops` (81 objects)

### 2.1 Inventory from system.tables (ts 2026-09-30 14:04)
```sql
SELECT database, name, engine, partition_key, sorting_key, primary_key, total_rows, formatReadableSize(total_bytes) AS total_bytes_h, total_bytes, dependencies_database, dependencies_table, has_own_data, storage_policy FROM system.tables WHERE database IN ('pulse','ops') ORDER BY database, total_bytes DESC NULLS LAST, name
```
```sql
SELECT database, name, engine_full FROM system.tables WHERE database IN ('pulse','ops') AND engine LIKE '%MergeTree%' ORDER BY database, name
```
81 objects = 64 MergeTree-family tables (56 pulse + 8 ops) + 7 MaterializedViews + 2 Null tables + 1 View (`pulse.trades_ohlc`) + 7 ops views (`v_ch_*`).

**Dependency graph (measured from `dependencies_table`, NOT from the audit):**
- `trades` → `mint_daily_mv`, `candles_1s_mv`, `trader_pnl_daily_mv` (3 MVs fire on every trades insert)
- `candles_1s` → `mint_price_summary_mv`, `candles_1m_mv` (**chained**: candles_1m and mint_price_summary are fed from candles_1s, not from trades)
- `candles_1m_backfill_null` (Null) → `candles_1m_backfill_mv` → candles_1m ; `mint_daily_backfill_null` (Null) → `mint_daily_backfill_mv` → mint_daily
- Every trades insert therefore fans out to 5 MV inserts in sequence (`parallel_view_processing = 0`): trades → mint_daily, candles_1s, trader_pnl_daily, then candles_1s → candles_1m, mint_price_summary.

| database.table | engine | partition | ORDER BY | TTL | settings beyond index_granularity=8192 | rows (system.tables) | bytes |
|---|---|---|---|---|---|---|---|
| pulse.trades | ReplacingMergeTree(block_time) | toYYYYMMDD(block_time) | (slot, signature, event_index) | toDateTime(block_time)+60 d TO VOLUME 'cold' | storage_policy hot_cold, max_suspicious_broken_parts 1000, non_replicated_deduplication_window 1000, ttl_only_drop_parts 1 | 1,758,705,187 | 283.35 GiB |
| pulse.transfers | RMT(block_time) | day | (mint, slot, signature, event_index) | +30 d TO VOLUME 'cold' | hot_cold, ttl_only_drop_parts 1, dedup window 1000 | 388,169,044 | 38.75 GiB |
| pulse.candles_1s | AggregatingMergeTree | toYYYYMMDD(ts) | (mint, ts) | ts + 30 d | ttl_only_drop_parts 1, dedup window 1000 | 193,227,093 | 12.91 GiB |
| pulse.trader_pnl_daily | AMT | toYYYYMM(day) | (mint, trader, day) | day + 90 d | dedup window 1000 | 146,985,482 | 10.27 GiB |
| pulse.holder_state | RMT(ver) | none | (mint, owner) | **none** | dedup window 1000 | 161,737,225 | 8.74 GiB |
| pulse.candles_1m | AMT | toYYYYMMDD(ts) | (mint, ts) | ts + 365 d | ttl_only_drop_parts 1, dedup 1000 | 69,562,071 | 4.74 GiB |
| pulse.trades_unpriced | RMT (no version col) | day | (reason, mint, slot, signature, event_index) | +30 d delete | ttl_only_drop_parts 1 | 29,808,667 | 2.82 GiB |
| pulse.cohorts | RMT(updated_at) | none | mint | none | max_suspicious_broken_parts 1000 | 4,223,478 | 2.07 GiB |
| pulse.mint_daily | AMT | toYYYYMM(day) | (mint, day) | **none** | dedup 1000 | 6,593,621 | 1.68 GiB |
| pulse.creates | RMT(block_time) | tuple() | mint | none | max_suspicious_broken_parts 1000, deduplicate_merge_projection_mode 'rebuild'; PROJECTION p_by_creator | 4,185,886 | 1.17 GiB |
| pulse.token_card | RMT(ver) | tuple() | (chain, mint) | none | **index_granularity 1024**, dedup 1000; 2 skip indexes g1 | 2,530,475 | 577.9 MiB |
| pulse.holder_snapshots | RMT(ts) | none | (mint, ts) | none | max_suspicious_broken_parts 1000 | 1,586,612 | 453 MiB |
| pulse.programs_undecoded | RMT | day(window_start) | (program, window_start) | +14 d | ttl_only_drop_parts 1 | 1,841,039 | 329 MiB |
| pulse.wallet_links | RMT(first_seen) | none | wallet | none | | 3,419,891 | 276 MiB |
| pulse.coverage | RMT(updated_at) | none | mint | none | max_suspicious_broken_parts 1000 | 2,474,188 | 150 MiB |
| pulse.mint_price_summary | AMT | tuple() | mint | none | | 2,377,503 | 131 MiB |
| pulse.holder_book_meta | RMT(ver) | none | mint | none | | 2,110,752 | 124 MiB |
| pulse.slot_expected | RMT(flushed_at) | day(flushed_at) | (slot, writer_epoch) | flushed_at + 90 d | ttl_only_drop_parts 1 | 6,344,147 | 79 MiB |
| pulse.quote_price_log | MergeTree | month(ts) | (mint, ts) | +400 d | | 2,389,468 | 60.6 MiB |
| pulse.fee_claims | MergeTree | none | (claimer, block_time, signature, event_index) | none | dedup 1000 | 627,183 | 57 MiB |
| pulse.graduations | RMT(block_time) | tuple() | mint | none | max_suspicious_broken_parts 1000 | 332,606 | 47 MiB |
| pulse.pools | RMT(ver) | none | (mint, venue, pool) | none | | 470,151 | 45 MiB |
| pulse.exec_fee_inflated | RMT(observed_at) | tuple() | mint | none | | 229,473 | 11.9 MiB |
| pulse.txs_undecodable | RMT | day(window_start) | (venue, window_start) | +14 d | ttl_only_drop_parts 1 | 12,599 | 7.0 MiB |
| pulse.holder_book | MergeTree | none | (mint, snap_ts, owner) | snap_ts + 2 h | | 136,834 | 6.6 MiB |
| pulse.ingest_breaks | RMT(updated_at) | tuple() | (kind, slot_from, slot_to) | none | | 238,662 | 6.5 MiB |
| pulse.dex_checked | RMT(checked_at) | none | mint | none | | 170,123 | 5.9 MiB |
| pulse.trade_key_breaks | MergeTree | month(detected_at) | (day, mint, kind) | +400 d | ttl_only_drop_parts 1 | 33,314 | 3.1 MiB |
| pulse.creator_launch_history | RMT(read_at) | none | creator | none | | 29,766 | 1.6 MiB |
| pulse.wallet_transfers | RMT(block_time) | day | (owner, slot, signature, event_index) | ingest_time + 90 d TO VOLUME 'cold' | hot_cold | 9,407 | 1.2 MiB |
| pulse.venue_reconciler_price_events | MergeTree | none | (mint, observed_at) | +90 d | index_granularity 1024 | 16,920 | 930 KiB |
| pulse.candle_repair_queue | RMT(ver) | none | (day, mint) | day + 400 d | | 14,661 | 658 KiB |
| pulse.dex_orders | MergeTree | none | (mint, order_type, payment_at, observed_at) | none | dedup 1000 | 21,943 | 618 KiB |
| pulse.shed_ranges | RMT(shed_at) | month | (table, partition, min_slot, reason) | none | | 31,875 | 598 KiB |
| pulse.token_boosts | MergeTree | none | (mint, payment_at, boost_id) | none | dedup 1000 | 16,563 | 186 KiB |
| pulse.candle_day_trust | RMT(version) | none | (rung, day) | | | 337 | 15 KiB |
| pulse.candles_1m_backfill_ledger | RMT(done_at) | none | day | | | 354 | 8 KiB |
| pulse.creates_provisional | RMT | none | (mint, signature) | | | 28 | 6.6 KiB |
| pulse.watermark | RMT(updated_at) | none | id | | | 6 | 4.7 KiB |
| pulse.mint_daily_backfill_ledger | RMT(done_at) | none | day | | | 448 | 4 KiB |
| pulse.mint_daily_confirmed | RMT(confirmed_at) | tuple() | day | | | 61 | 2 KiB |
| pulse.token_card_backfill_ledger | RMT(done_at) | none | unit | | | 64 | 1 KiB |
| pulse.schema_fingerprint / ingest_pins / slot_shortfall / slot_shortfall_judged / candle_repair_owner | RMT / MergeTree | | | | | 1 / 3 / 1 / 1 / 1 | < 1 KiB each |
| pulse.candle_unsafe_days, candle_unsafe_mints, exports, mint_daily_repair_pending (TTL 30 d WHERE state=0), mint_decimals, mint_decimals_conflicts, trader_pnl_backfill_ledger, transfers_backfill_capped, transfers_backfill_cursor | RMT | | | | | **0 rows** (9 empty tables) | 0 |
| pulse.candles_1m_backfill_null, mint_daily_backfill_null | Null | | | | | | |
| ops.query_burn_hourly | MergeTree | month(hour) | (hour, normalized_query_hash, user, query_kind, exception_code) | hour + 400 d | ttl_only_drop_parts 1 | 57,367 | 4.6 MiB |
| ops.ch_query_shapes_hourly | MergeTree | month | (hour, lane, outcome, main_table, shape_hash) | +400 d | | 98,576 | 3.6 MiB |
| ops.ch_query_shapes | RMT(last_seen) | none | shape_hash | last_seen + 400 d | | 8,259 | 1.1 MiB |
| ops.ch_parts_hourly | MergeTree | month | (hour, table, event_type) | +400 d | | 48,173 | 927 KiB |
| ops.ch_storage_snapshot | MergeTree | month(ts) | (ts, table, disk_name) | +400 d | | 14,700 | 283 KiB |
| ops.resource_pressure_hourly | MergeTree | month | (hour, scope, target, resource, kind) | +400 d | ttl_only_drop_parts 1 | 12,002 | 133 KiB |
| ops.ch_server_snapshot | MergeTree | month | (metric, ts) | +400 d | | 12,096 | 68 KiB |
| ops.ch_partition_age_reads_hourly | MergeTree | month | (hour, table, age_bucket) | +400 d | | 5,147 | 39 KiB |
| ops.v_ch_counters_daily, v_ch_partition_age_daily, v_ch_reads_daily, v_ch_storage_latest, v_ch_top_shapes_daily, v_ch_trades_scans_daily, v_ch_writes_daily | View | | | | | | |

Notes: `min_age_to_force_merge_seconds` is set on **no** table (merge_tree_settings default 0). `ttl_only_drop_parts = 1` on trades, transfers, candles_1s, candles_1m, trades_unpriced, programs_undecoded, txs_undecodable, slot_expected, trade_key_breaks, ops.query_burn_hourly, ops.resource_pressure_hourly. `non_replicated_deduplication_window = 1000` on trades, transfers, candles_1s, candles_1m, mint_daily, trader_pnl_daily, holder_state, token_card, fee_claims, dex_orders, token_boosts; 0 elsewhere.

### 2.2 Active parts per table per disk (system.parts, ts 2026-09-30 14:04)
```sql
SELECT database, table, disk_name, count() AS parts, uniqExact(partition_id) AS partitions, sum(rows) AS rows_sum, sum(bytes_on_disk) AS bod, formatReadableSize(sum(bytes_on_disk)) AS on_disk_h, sum(data_compressed_bytes) AS compressed, sum(data_uncompressed_bytes) AS uncompressed, round(sum(data_uncompressed_bytes)/sum(data_compressed_bytes),2) AS ratio, sum(marks) AS marks_sum, sum(primary_key_bytes_in_memory) AS pk_mem, countIf(part_type='Compact') AS compact, countIf(part_type='Wide') AS wide, min(partition_id) AS oldest_partition, max(partition_id) AS newest_partition, min(min_time) AS min_t, max(max_time) AS max_t FROM system.parts WHERE database IN ('pulse','ops') AND active GROUP BY database, table, disk_name ORDER BY bod DESC
```
| table | disk | active parts | partitions | rows | on disk | uncompressed | ratio | marks | pk mem | compact / wide | oldest → newest partition | min_time → max_time |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| trades | default | **305** | 56 | 888,740,499 | **144.92 GiB** | 267.6 GiB | 1.85 | 112,701 | 10.9 MiB | 78 / 227 | 20260806 → 20260930 | 2026-08-06 15:34 → 14:03:59 |
| trades | blob | **1,365** | **451** | 869,967,521 | **138.44 GiB** | 237.2 GiB | 1.72 | 112,729 | 1.1 MiB | **1,045 / 320** | 20240820 → 20260816 | 2024-08-20 → 2026-08-16 13:07 |
| trades total | | 1,670 | 507 | 1,758,708,020 | 283.36 GiB | | 1.78 | 225,430 | | | | **blob share of bytes = 48.9 %, of rows = 49.5 %** |
| transfers | blob | 1,936 | 859 | 372,071,736 | 37.38 GiB | 90.3 GiB | 2.42 | 48,475 | 3.3 MiB | 1,760 / 176 | 20240129 → 20260830 | 2024-01-29 → 2026-08-30 |
| transfers | default | 92 | 30 | 16,098,741 | 1.37 GiB | | 2.74 | 2,120 | | 55 / 37 | 20260831 → 20260930 | |
| candles_1s | default | 167 | 32 | 193,228,176 | 12.91 GiB | | 2.08 | 23,856 | 1.3 MiB | 48 / 119 | 20260825 → 20260930 | |
| trader_pnl_daily | default | 24 | 2 | 146,984,704 | 10.27 GiB | | 1.97 | 17,981 | 1.6 MiB | 6 / 18 | 202608 → 202609 | |
| holder_state | default | 16 | 1 | 161,743,835 | 8.74 GiB | | 2.19 | 19,769 | 2.0 MiB | 4 / 12 | all | |
| candles_1m | default | **629** | **366** | 69,561,956 | 4.74 GiB | | 2.03 | 9,554 | 519 KiB | 345 / 284 | 20250930 → 20260930 | |
| trades_unpriced | default | 110 | 29 | 29,808,807 | 2.82 GiB | | 2.47 | 3,951 | | 46 / 64 | 20260831 → 20260930 | |
| cohorts | default | 11 | 1 | 4,223,478 | 2.07 GiB | 2.34 GiB | **1.13** | 575 | | 3 / 8 | | |
| mint_daily | default | 46 | 19 | 6,593,671 | 1.68 GiB | | 1.23 | 887 | | 31 / 15 | 202408 → 202609 | |
| creates | default | 14 | 1 | 4,185,896 | 1.17 GiB (bytes_on_disk) / 949 MiB data_compressed | 1.11 GiB | **1.20 on data columns** (bytes_on_disk includes the 247 MiB projection, giving the 0.95 "ratio" if computed on bytes_on_disk) | 534 | | 7 / 7 | | |
| token_card | default | 12 | 1 | 2,530,490 | 577.9 MiB | 846 MiB | 1.49 | 2,502 | 132 KiB | 5 / 7 | | |
| holder_snapshots | default | 9 | 1 | 1,586,612 | 453 MiB | | 2.75 | 209 | | 5 / 4 | | |
| programs_undecoded | default | 29 | 6 | 1,841,039 | 329 MiB | | 1.48 | 268 | | 15 / 14 | 20260925 → 20260930 | |
| wallet_links | default | 8 | 1 | 3,419,891 | 276 MiB | | 1.22 | 431 | | 5 / 3 | | |
| coverage | default | 9 | 1 | 2,474,187 | 150 MiB | | 1.24 | 316 | | 5 / 4 | | |
| mint_price_summary | default | 9 | 1 | 2,378,137 | 131 MiB | | 1.06 | 307 | | 5 / 4 | | |
| holder_book_meta | default | 10 | 1 | 2,110,780 | 124 MiB | | 1.41 | 275 | | 6 / 4 | | |
| slot_expected | default | 49 | 22 | 6,344,184 | 79 MiB | | 2.52 | 855 | | 41 / 8 | 20260909 → 20260930 | |
| quote_price_log | default | 8 | 1 | 2,389,702 | 60.6 MiB | | 4.03 | 305 | | 3 / 5 | 202609 | min_time 2026-09-26 (table was truncated/re-created ~09-26) |
| fee_claims | default | 6 | 1 | 627,188 | 57 MiB | | 2.25 | 87 | | 4 / 2 | | |
| graduations | default | 9 | 1 | 332,606 | 47 MiB | | 1.09 | 56 | | 7 / 2 | | |
| pools | default | 7 | 1 | 469,673 | 45 MiB | | 1.62 | 70 | | 4 / 3 | | |
| exec_fee_inflated | default | 7 | 1 | 229,494 | 11.9 MiB | | 1.61 | 40 | | 6 / 1 | | |
| txs_undecodable | default | 29 | 10 | 12,599 | 7.0 MiB | | 1.17 | 58 | | 29 / 0 | 20260917 → 20260930 | |
| holder_book | default | 3 | 1 | 136,834 | 6.6 MiB | | 2.09 | | | 2 / 1 | | |
| ingest_breaks | default | 4 | 1 | 238,663 | 6.5 MiB | | 5.30 | | | 2 / 2 | | |
| dex_checked | default | 5 | 1 | 170,123 | 5.9 MiB | | 1.51 | | | 5 / 0 | | |
| wallet_transfers | default | 81 | 62 | 9,407 | 1.2 MiB | | 1.67 | 162 | | 81 / 0 | 20260731 → 20260930 | 81 parts for 9.4 k rows |
| trade_key_breaks / creator_launch_history / venue_reconciler_price_events / candle_repair_queue / dex_orders / shed_ranges / token_boosts / ledgers / singletons | default | 5 / 4 / 5 / 3 / 5 / 8 / 4 / 1-4 | | | < 3.1 MiB each | | | | | all compact | | |
| ops.* (8 tables) | default | 1-4 parts each | 1 | 5 k - 99 k | 39 KiB - 4.6 MiB | | 2.3 - 7.1 | | | | 202609 | ops rollups since 2026-09-10 / 09-16 / 09-20 / 09-26 |

- Server-wide from system.parts: pulse+ops active parts = **7,158** (trades 1,670 + transfers 2,028 + candles_1m 629 + candles_1s 167 + trades_unpriced 110 + slot_expected 49 + wallet_transfers 81 + mint_daily 46 + others); `system.*` log tables add ~90; `PartsActive` metric 7,225.

### 2.3 Inactive (outdated) parts per table (ts 2026-09-30 14:05)
```sql
SELECT table, disk_name, count() AS inactive_parts, sum(rows) AS rows_sum, formatReadableSize(sum(bytes_on_disk)) AS bytes_h, sum(bytes_on_disk) AS bytes, min(modification_time) AS oldest_mod FROM system.parts WHERE database = 'pulse' AND NOT active GROUP BY table, disk_name ORDER BY inactive_parts DESC
```
| table | inactive parts | rows | bytes | oldest modification |
|---|---|---|---|---|
| **txs_undecodable** | **1,170** | 521,215 | 286.8 MiB | 13:55 (all < 8 min old: `old_parts_lifetime` 480 s churn from mutations) |
| holder_book_meta | 190 | 1.38 M | 79 MiB | 13:57 |
| creates | 172 | 116 k | 33 MiB | 13:57 |
| candles_1m | 151 | 206 k | 17 MiB | 09:58 |
| mint_daily | 151 | 62 k | 17 MiB | 13:57 |
| mint_price_summary | 148 | 493 k | 27 MiB | |
| trader_pnl_daily | 147 | 587 k | 43 MiB | 11:19 |
| trades | 147 | 584 k | **122.7 MiB** | 13:50 |
| candles_1s | 139 | 315 k | 22 MiB | |
| holder_state | 127 | 1.06 M | 58 MiB | |
| transfers | 126 | 1.95 M | 155 MiB | 09:34 |
| token_card / trades_unpriced / quote_price_log / slot_expected / pools / watermark | 122 / 122 / 122 / 116 / 114 / **114** | | | watermark: 114 inactive parts for a 5-row table |
| cohorts 99, coverage 79, wallet_links 74, fee_claims 66, exec_fee_inflated 60, graduations 56, shed_ranges 48, ingest_breaks 39, holder_snapshots 24, dex_checked 18, others < 15 | | | | |
| **total pulse inactive** | **4,110 parts** | | **~1.19 GiB** | all on disk `default`; none on blob |

### 2.4 Skipping indexes, projections, detached parts (ts 2026-09-30 14:05)
```sql
SELECT database, table, name, type, type_full, expr, granularity, data_compressed_bytes, data_uncompressed_bytes, marks FROM system.data_skipping_indices WHERE database IN ('pulse','ops') ORDER BY data_compressed_bytes DESC
```
| table.index | type | expr | granularity | compressed | marks |
|---|---|---|---|---|---|
| trades.idx_trader | bloom_filter(0.01) | trader | 4 | **470.3 MiB** | 200,170 |
| trades.idx_mint | bloom_filter(0.01) | mint | 4 | 56.5 MiB | 213,473 |
| token_card.idx_name_ngram | ngrambf_v1(3,4096,2,0) | lower(name) | 1 | 9.0 MiB | 3,366 |
| creates.idx_symbol_lc | bloom_filter(0.01) | lower(symbol) | 4 | 2.3 MiB | 1,162 |
| token_card.idx_symbol_lc | bloom_filter(0.01) | lower(symbol) | 1 | 2.1 MiB | 5,975 |
| creates.idx_name_ngram | ngrambf_v1 | lower(name) | 4 | 526 KiB | 962 |
Skip-index marks total 425,108 (vs IndexMarkCacheFiles 2.39 M = per-part per-index files across active+outdated parts).

Projections: `system.projections` query hit the proxy flake twice; from `create_table_query`: only **`creates.p_by_creator (SELECT creator, mint, block_time ORDER BY creator, mint)`** exists in pulse/ops. No projection on trades. (Sizes: see retry in 2.6 if it succeeded.)

```sql
SELECT database, table, reason, count() AS n, min(modification_time) AS oldest, max(modification_time) AS newest, sum(bytes_on_disk) AS bytes FROM system.detached_parts GROUP BY database, table, reason ORDER BY n DESC
```
| table | reason | n | window | bytes |
|---|---|---|---|---|
| pulse.trades | broken-on-start | **848** | 2026-06-13 06:53 → 06-15 23:23 | 0 |
| pulse.transfers | broken-on-start | 106 | same | 0 |
| pulse.holder_snapshots / cohorts / coverage / wallet_links / watermark | broken-on-start | 46 / 25 / 12 / 9 / 3 | same | 0 |
| system.asynchronous_metric_log / part_log_0 / text_log / query_log_0 / metric_log / processors_profile_log / trace_log_0 | broken-on-start | 20 / 15 / 13 / 13 / 12 / 11 / 11 | same | 0 |
| **total** | | **1,144** (= NumberOfDetachedParts) | all from the 2026-06-13..15 restore incident | **0 bytes** (empty directories) |

### 2.5 Full CREATE statements (ts 2026-09-30 14:05)
```sql
SELECT name, create_table_query FROM system.tables WHERE database = 'pulse' AND name IN ('trades','transfers','candles_1s','candles_1m','mint_daily','trader_pnl_daily','mint_price_summary','holder_state','trades_unpriced','token_card','creates','coverage') ORDER BY name
```
```sql
SELECT name, create_table_query FROM system.tables WHERE database = 'pulse' AND engine = 'MaterializedView' ORDER BY name
```

**pulse.trades** (45 columns; only `block_time` has a codec; `ingest_time` MATERIALIZED now64(3); `tx_index` DEFAULT 4294967295; `ohlc_main` DEFAULT 2; NO `lane` column — lane exists only in the writer's `log_comment`):
```sql
CREATE TABLE pulse.trades (`block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)), `slot` UInt64, `signature` String, `event_index` Int32, `mint` String, `trader` String, `creator` String, `side` LowCardinality(String), `ix_name` LowCardinality(String), `sol_amount_lamports` UInt64, `token_amount_raw` UInt64, `token_decimals` UInt8 DEFAULT 0, `token_decimals_known` UInt8 DEFAULT 0, `token_decimals_authority` UInt8 DEFAULT 0, `token_decimals_source` LowCardinality(String) DEFAULT 'unknown', `fee_lamports` UInt64, `creator_fee_lamports` UInt64, `buyback_fee_lamports` UInt64, `is_mayhem` UInt8, `virtual_sol_reserves` UInt64, `virtual_token_reserves` UInt64, `real_sol_reserves` UInt64, `real_token_reserves` UInt64, `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3), `venue` LowCardinality(String) DEFAULT 'pump.fun', `writer_epoch` UInt64 DEFAULT 0, `network_fee_lamports` UInt64 DEFAULT 0, `counted_tip_lamports` UInt64 DEFAULT 0, `router_fee_gross_lamports` UInt64 DEFAULT 0, `pool` String DEFAULT '', `quote_mint` String DEFAULT '', `quote_amount_raw` UInt64 DEFAULT 0, `quote_decimals` UInt8 DEFAULT 0, `quote_virtual_reserve_raw` UInt128 DEFAULT 0, `quote_real_reserve_raw` UInt128 DEFAULT 0, `quote_usd` Float64 DEFAULT 0, `sol_usd` Float64 DEFAULT 0, `quote_path` String DEFAULT '', `quote_trust` LowCardinality(String) DEFAULT '', `pre_price_sol` Float64 DEFAULT 0, `post_price_sol` Float64 DEFAULT 0, `ohlc_side_pool` UInt8 DEFAULT 0, `tx_index` UInt32 DEFAULT 4294967295, `ohlc_main` UInt8 DEFAULT 2, INDEX idx_mint mint TYPE bloom_filter(0.01) GRANULARITY 4, INDEX idx_trader trader TYPE bloom_filter(0.01) GRANULARITY 4) ENGINE = ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time) ORDER BY (slot, signature, event_index) TTL toDateTime(block_time) + toIntervalDay(60) TO VOLUME 'cold' SETTINGS index_granularity = 8192, storage_policy = 'hot_cold', max_suspicious_broken_parts = 1000, non_replicated_deduplication_window = 1000, ttl_only_drop_parts = 1
```
**pulse.transfers**:
```sql
CREATE TABLE pulse.transfers (`block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)), `slot` UInt64, `signature` String, `event_index` Int32, `mint` String, `from_owner` String, `to_owner` String, `amount_raw` UInt64, `kind` LowCardinality(String), `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3), `venue` LowCardinality(String) DEFAULT 'pump.fun', `source` LowCardinality(String) DEFAULT '') ENGINE = ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time) ORDER BY (mint, slot, signature, event_index) TTL toDateTime(block_time) + toIntervalDay(30) TO VOLUME 'cold' SETTINGS index_granularity = 8192, storage_policy = 'hot_cold', ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000
```
**pulse.candles_1s**:
```sql
CREATE TABLE pulse.candles_1s (`mint` String, `ts` DateTime CODEC(DoubleDelta, ZSTD(1)), `open` AggregateFunction(argMin, Float64, Tuple(UInt64, Int32)), `high` SimpleAggregateFunction(max, Float64), `low` SimpleAggregateFunction(min, Float64), `close` AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)), `vol_sol` SimpleAggregateFunction(sum, Float64), `vol_token` SimpleAggregateFunction(sum, Float64), `trades` SimpleAggregateFunction(sum, UInt64), `buys` SimpleAggregateFunction(sum, UInt64), `sells` SimpleAggregateFunction(sum, UInt64)) ENGINE = AggregatingMergeTree PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts) TTL ts + toIntervalDay(30) SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000
```
**pulse.candles_1m**: identical column set to candles_1s; `PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts) TTL ts + toIntervalDay(365) SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000`.

**pulse.mint_daily**:
```sql
CREATE TABLE pulse.mint_daily (`mint` String, `day` Date, `min_slot` SimpleAggregateFunction(min, UInt64), `max_slot` SimpleAggregateFunction(max, UInt64), `first_sig` AggregateFunction(argMin, String, Tuple(UInt64, Int32)), `first_time` AggregateFunction(argMin, DateTime64(3, 'UTC'), Tuple(UInt64, Int32)), `last_sig` AggregateFunction(argMax, String, Tuple(UInt64, Int32)), `trades` SimpleAggregateFunction(sum, UInt64), `buys` SimpleAggregateFunction(sum, UInt64), `sells` SimpleAggregateFunction(sum, UInt64), `vol_lamports` SimpleAggregateFunction(sum, UInt64), `fees_lamports` SimpleAggregateFunction(sum, UInt64)) ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(day) ORDER BY (mint, day) SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```
**pulse.trader_pnl_daily**:
```sql
CREATE TABLE pulse.trader_pnl_daily (`mint` String, `trader` String, `day` Date, `buy_lamports` SimpleAggregateFunction(sum, UInt64), `sell_lamports` SimpleAggregateFunction(sum, UInt64), `buy_tokens_raw` SimpleAggregateFunction(sum, UInt64), `sell_tokens_raw` SimpleAggregateFunction(sum, UInt64), `buys` SimpleAggregateFunction(sum, UInt64), `sells` SimpleAggregateFunction(sum, UInt64), `first_trade` SimpleAggregateFunction(min, DateTime), `last_trade` SimpleAggregateFunction(max, DateTime)) ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(day) ORDER BY (mint, trader, day) TTL day + toIntervalDay(90) SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```
**pulse.mint_price_summary**:
```sql
CREATE TABLE pulse.mint_price_summary (`mint` String, `ath_high` SimpleAggregateFunction(max, Float64), `first_ts` SimpleAggregateFunction(min, DateTime), `last_ts` SimpleAggregateFunction(max, DateTime)) ENGINE = AggregatingMergeTree PARTITION BY tuple() ORDER BY mint SETTINGS index_granularity = 8192
```
**pulse.holder_state**:
```sql
CREATE TABLE pulse.holder_state (`mint` String, `owner` String, `balance_raw` UInt64, `slot` UInt64, `boot_epoch` UInt32, `ver` UInt64, `source` LowCardinality(String), `writer_epoch` UInt64 DEFAULT 0, `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3)) ENGINE = ReplacingMergeTree(ver) ORDER BY (mint, owner) SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000
```
**pulse.trades_unpriced** (note: this table DOES use ZSTD(1) on strings, unlike trades):
```sql
CREATE TABLE pulse.trades_unpriced (`chain` LowCardinality(String) DEFAULT 'solana', `reason` LowCardinality(String), `mint` String CODEC(ZSTD(1)), `quote_mint` String DEFAULT '' CODEC(ZSTD(1)), `venue` LowCardinality(String) DEFAULT '', `slot` UInt64, `signature` String CODEC(ZSTD(1)), `event_index` Int32, `block_time` DateTime64(3, 'UTC'), `trader` String CODEC(ZSTD(1)), `side` LowCardinality(String), `sol_amount_lamports` UInt64 DEFAULT 0, `token_amount_raw` UInt64 DEFAULT 0, `token_decimals` UInt8 DEFAULT 0, `quote_amount_raw` UInt64 DEFAULT 0, `detail` String DEFAULT '' CODEC(ZSTD(1)), `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(DoubleDelta, ZSTD(1)), `pool` String DEFAULT '' CODEC(ZSTD(1)), `quote_decimals` UInt8 DEFAULT 0, `token_decimals_known` UInt8 DEFAULT 0, `virtual_quote_reserve_raw` UInt128 DEFAULT 0, `real_quote_reserve_raw` UInt128 DEFAULT 0, `virtual_token_reserve_raw` UInt128 DEFAULT 0, `real_token_reserve_raw` UInt128 DEFAULT 0, `fee_quote_raw` UInt64 DEFAULT 0, `creator` String DEFAULT '' CODEC(ZSTD(1))) ENGINE = ReplacingMergeTree PARTITION BY toYYYYMMDD(block_time) ORDER BY (reason, mint, slot, signature, event_index) TTL toDateTime(block_time) + toIntervalDay(30) SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1
```
**pulse.token_card**:
```sql
CREATE TABLE pulse.token_card (`chain` LowCardinality(String) DEFAULT 'solana', `mint` String, `ver` UInt64, `name` String DEFAULT '', `symbol` String DEFAULT '', `uri` String DEFAULT '', `creator` String DEFAULT '', `launchpad` LowCardinality(String) DEFAULT '', `also_on` Array(LowCardinality(String)), `created_at` DateTime64(3) DEFAULT toDateTime64(0, 3), `create_slot` UInt64 DEFAULT 0, `creation_anchored` UInt8 DEFAULT 0, `decimals` UInt8 DEFAULT 0, `decimals_known` UInt8 DEFAULT 0, `supply_raw` UInt128 DEFAULT 0, `supply_resolved` UInt8 DEFAULT 0, `token_program` LowCardinality(String) DEFAULT '', `image_url` String DEFAULT '', `description` String DEFAULT '', `twitter` String DEFAULT '', `website` String DEFAULT '', `telegram` String DEFAULT '', `dex_paid` UInt8 DEFAULT 0, `dex_paid_at` DateTime DEFAULT toDateTime(0), `lp_burned` UInt8 DEFAULT 0, `graduated` UInt8 DEFAULT 0, `graduated_at` DateTime64(3) DEFAULT toDateTime64(0, 3), `identity_src` LowCardinality(String) DEFAULT 'unknown', `identity_rank` UInt8 DEFAULT 0, `updated_at` DateTime MATERIALIZED now(), `lp_burned_known` UInt8 DEFAULT 0, INDEX idx_symbol_lc lower(symbol) TYPE bloom_filter(0.01) GRANULARITY 1, INDEX idx_name_ngram lower(name) TYPE ngrambf_v1(3, 4096, 2, 0) GRANULARITY 1) ENGINE = ReplacingMergeTree(ver) PARTITION BY tuple() ORDER BY (chain, mint) SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 1000
```
**pulse.creates**:
```sql
CREATE TABLE pulse.creates (`block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)), `slot` UInt64, `signature` String, `mint` String, `creator` String, `name` String, `symbol` String, `uri` String, `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3), `venue` LowCardinality(String) DEFAULT 'pump.fun', INDEX idx_symbol_lc lower(symbol) TYPE bloom_filter(0.01) GRANULARITY 4, INDEX idx_name_ngram lower(name) TYPE ngrambf_v1(3, 4096, 2, 0) GRANULARITY 4, PROJECTION p_by_creator (SELECT creator, mint, block_time ORDER BY creator, mint)) ENGINE = ReplacingMergeTree(block_time) PARTITION BY tuple() ORDER BY mint SETTINGS index_granularity = 8192, max_suspicious_broken_parts = 1000, deduplicate_merge_projection_mode = 'rebuild'
```
**pulse.coverage**:
```sql
CREATE TABLE pulse.coverage (`mint` String, `birth_slot` UInt64, `have_from` UInt64, `have_to` UInt64, `reached_birth` UInt8, `updated_at` DateTime64(3, 'UTC'), `venue` LowCardinality(String) DEFAULT 'pump.fun') ENGINE = ReplacingMergeTree(updated_at) ORDER BY mint SETTINGS index_granularity = 8192, max_suspicious_broken_parts = 1000
```

**Materialized views** (source → target; SELECT bodies abbreviated where > 1 kB, full text captured in the query above):
- `candles_1s_mv`: **FROM pulse.trades** → candles_1s. Computes `ord = (if(block_time >= '2026-08-25', slot*2^30 + if(slot >= 451719008 AND tx_index < 2^30, tx_index, cityHash64(signature) & (2^30-1)), slot), event_index)`, `price_sol` = multiIf(post_price_sol>0, post_price_sol, pumpswap-reserve formula, virtual/real reserve fallback), `open_price` = multiIf(pre_price_sol>0, ..., pump.fun virtual pre-trade formula, ...), `is_dust` (pumpswap/cpmm/damm_v2 with < 0.1 SOL reserves), `ohlc_eligible` = NOT is_dust AND ohlc_side_pool=0 AND price within 10x of the executed sol/token ratio AND isFinite(open_price) AND open_price>0 AND ohlc_main != 0; then argMinIfState(open), max(high), min(low), argMaxIfState(close), sum(vol_sol), sum(vol_token), count(), countIf(buy), countIf(sell) `WHERE isFinite(price_sol) AND price_sol > 0 GROUP BY mint, toStartOfSecond(block_time)`. (4.7 kB body.)
- `candles_1m_mv`: **FROM pulse.candles_1s** → candles_1m: `SELECT mint, toStartOfInterval(ts, 1 minute) AS ts, argMinMergeState(open), max(high), min(low), argMaxMergeState(close), sum(vol_sol), sum(vol_token), sum(trades), sum(buys), sum(sells) FROM pulse.candles_1s GROUP BY mint, bucket` (re-folds every inserted 1s block into 1m rows: one 1m part per trades insert).
- `candles_1m_backfill_mv`: FROM `candles_1m_backfill_null` → candles_1m: same body as candles_1s_mv but bucketed to 1 minute (the re-seed path).
- `mint_daily_mv`: FROM pulse.trades `WHERE block_time >= '2026-08-07'` → mint_daily: min/max slot, argMinState(signature/ block_time, ord), argMaxState(signature, ord), count, buys, sells, sum(sol_amount_lamports), fees with the 0.55/0.1 cap formula, GROUP BY mint, toDate(block_time). Note `ord` here uses `cityHash64(signature)` only (no tx_index branch) — **differs from candles_1s_mv ordering** for slots >= 451719008.
- `mint_daily_backfill_mv`: FROM mint_daily_backfill_null → mint_daily, same body.
- `mint_price_summary_mv`: **FROM pulse.candles_1s** → mint_price_summary: `SELECT mint, max(high) AS ath_high, min(ts), max(ts) FROM candles_1s GROUP BY mint`.
- `trader_pnl_daily_mv`: FROM pulse.trades `WHERE trader != '' AND block_time >= '2026-08-08'` → trader_pnl_daily: sumIf buy/sell lamports and tokens, countIf buys/sells, min/max(toDateTime(block_time)) GROUP BY mint, trader, day.

---

## PART 3 — Parts, partitions, merges (measured 2026-09-30 14:18-14:40 UTC)

### 3.1 trades / transfers per month per disk (ts 2026-09-30 14:18:19)
```sql
SELECT now() AS ts, table, substring(partition_id,1,6) AS month, disk_name, uniqExact(partition_id) AS partitions, count() AS parts, sum(rows) AS rows, sum(bytes_on_disk) AS bytes FROM system.parts WHERE database='pulse' AND table IN ('trades','transfers') AND active GROUP BY table, month, disk_name ORDER BY table, month, disk_name
```
**pulse.trades**
| month | disk | partitions | parts | rows | bytes |
|---|---|---|---|---|---|
| 202408 | blob | 1 | 1 | 4 | 3.3 KB |
| 202502 | blob | 1 | 1 | 46 | 10.9 KB |
| 202505 | blob | 17 | 17 | 687 | 132 KB |
| 202506 | blob | 20 | 20 | 1,426 | 248 KB |
| 202507 | blob | 31 | 31 | 4,720 | 735 KB |
| 202508 | blob | 31 | 31 | 5,607 | 856 KB |
| 202509 | blob | 30 | 30 | 5,119 | 910 KB |
| 202510 | blob | 31 | 31 | 2,594 | 492 KB |
| 202511 | blob | 30 | 30 | 4,574 | 760 KB |
| 202512 | blob | 31 | 31 | 8,097 | 1.2 MB |
| 202601 | blob | 31 | 31 | 4,942 | 831 KB |
| 202602 | blob | 28 | 28 | 25,723 | 3.7 MB |
| 202603 | blob | 31 | 31 | 20,718 | 2.9 MB |
| 202604 | blob | 30 | 30 | 19,055 | 2.9 MB |
| 202605 | blob | 31 | 38 | 37,771 | 6.5 MB |
| 202606 | blob | 30 | 35 | 76,272,231 | 13.05 GB |
| 202607 | blob | 31 | **579** | 496,102,691 | 86.13 GB |
| 202608 | blob | 16 | **370** | 297,451,516 | 49.44 GB |
| 202608 | default | 26 | 108 | 351,863,324 | 59.68 GB |
| 202609 | default | 30 | 196 | 537,082,295 | 95.97 GB |
- 2024-08 .. 2026-05: **384 blob partitions / 391 parts holding 141,083 rows / 22.4 MB total** = history-walk dust (0.008 % of rows, 0.008 % of bytes, but 23 % of trades parts and 76 % of trades partitions). Real volume starts 2026-06.
- 2026-07 alone: 579 blob parts for 31 days (18.7/partition); 2026-08 blob half: 370 parts for 16 days (23/partition).

**pulse.transfers**
| month | disk | partitions | parts | rows | bytes |
|---|---|---|---|---|---|
| 202401 .. 202605 (29 months) | blob | 798 | 843 | 195,146 | 25.4 MB |
| 202606 | blob | 30 | 54 | 19,109,805 | 1.93 GB |
| 202607 | blob | 30 | 159 | 25,936,738 | 2.81 GB |
| 202608 | blob | 30 | **857** | 326,827,778 | 35.36 GB |
| 202608 | default | 1 | 2 | 20,895 | 2.5 MB |
| 202609 | default | 29 | 92 | 16,200,100 | 1.48 GB |
(per-month rows for the dust months, from the same query: 202401 3, 202402 61, 202403 836, 202404 971, 202405 338, 202406 312, 202407 517, 202408 1,016, 202409 421, 202410 1,402, 202411 4,194, 202412 3,436, 202501 3,129, 202502 752, 202503 397, 202504 1,652, 202505 902, 202506 985, 202507 17,000, 202508 12,086, 202509 8,529, 202510 4,150, 202511 4,045, 202512 8,948, 202601 8,658, 202602 25,377, 202603 31,718, 202604 34,342, 202605 22,352.)
- transfers: 2026-08 on blob is **84 % of the table's rows (327 M of 388 M) and 42 % of its parts** — September 2026 on hot disk holds only 16.2 M rows (transfers volume dropped ~20x from Aug to Sep: 10.9 M/day → 0.56 M/day; see 4.7).

### 3.2 Top 30 partitions by part count (ts 14:18:38)
```sql
SELECT now() AS ts, table, partition_id, disk_name, count() AS parts, sum(rows) AS rows, sum(bytes_on_disk) AS bytes FROM system.parts WHERE database='pulse' AND table IN ('trades','transfers') AND active GROUP BY table, partition_id, disk_name ORDER BY parts DESC LIMIT 30
```
| table | partition | disk | parts | rows | bytes |
|---|---|---|---|---|---|
| transfers | 20260825 | blob | **321** | 13,040,356 | 1.38 GB |
| trades | 20260731 | blob | **293** | 19,926,460 | 3.31 GB |
| transfers | 20260827 | blob | **291** | 6,726,210 | 749 MB |
| trades | 20260810 | blob | 101 | 16,505,846 | 2.80 GB |
| trades | 20260816 | blob | 80 | 7,970,657 | 1.28 GB |
| transfers | 20260826 | blob | 33 | 431,878 | 51 MB |
| transfers | 20260828 | blob | 27 | 4,446,198 | 477 MB |
| transfers | 20260707 | blob | 26 | 641,067 | 41 MB |
| transfers | 20260801 | blob | 24 | 12,870,642 | 1.26 GB |
| trades | 20260805 | blob | 21 | 22,037,086 | 3.62 GB |
| transfers | 20260726 | blob | 21 | 10,707,380 | 1.25 GB |
| trades | 20260803 | blob | 20 | 29,739,188 | 4.97 GB |
| trades | 20260815 | blob | 19 | 15,107,940 | 2.50 GB |
| trades | 20260806 | blob | 19 | 20,108,191 | 3.25 GB |
| trades | 20260726 | blob | 17 | 15,015,368 | 2.64 GB |
| trades | 20260711 | blob | 16 | 16,387,695 | 2.90 GB |
| trades | 20260929 | default | 15 | 18,209,161 | 3.69 GB |
| trades | 20260814 | blob | 15 | 15,351,474 | 2.61 GB |
| trades | 20260730 | blob | 15 | 20,522,969 | 3.45 GB |
| transfers | 20260802 | blob | 15 | 12,238,312 | 1.32 GB |
| trades | 20260707 / 20260727 / 20260725 | blob | 14 / 14 / 14 | 17.4 M / 19.3 M / 12.7 M | 3.0 / 3.3 / 2.2 GB |
| trades | 20260721 / 20260809 | blob | 13 / 13 | 11.7 M / 15.6 M | 1.9 / 2.6 GB |
| transfers | 20260807 | blob | 12 | 12,516,147 | 1.38 GB |
| trades | 20260728 / 20260705 / 20260729 | blob | 12 / 12 / 12 | 19.0 M / 27.6 M / 20.4 M | 3.3 / 4.7 / 3.5 GB |
| trades | 20260920 | default | 12 | 19,112,672 | 3.55 GB |
- Three partitions (transfers 20260825, 20260827; trades 20260731) hold 905 of the 3,305 blob parts (27 %). `prefer_not_to_merge = 1` on the cold volume means these will never compact. MaxPartCountForPartition (321) = transfers 20260825 on blob.

### 3.3 Dust partitions, small parts, large parts (ts 14:18:38)
```sql
SELECT now() AS ts, table, disk_name, countIf(prows < 1000) AS dust_partitions, sumIf(prows, prows < 1000) AS dust_rows, sumIf(pbytes, prows < 1000) AS dust_bytes, sumIf(pparts, prows < 1000) AS dust_parts, count() AS partitions FROM (SELECT table, disk_name, partition_id, sum(rows) AS prows, sum(bytes_on_disk) AS pbytes, count() AS pparts FROM system.parts WHERE database='pulse' AND table IN ('trades','transfers') AND active GROUP BY table, disk_name, partition_id) GROUP BY table, disk_name ORDER BY table, disk_name
```
| table | disk | partitions | partitions < 1,000 rows | their rows | their bytes | their parts |
|---|---|---|---|---|---|---|
| trades | blob | 451 | **345** | 81,059 | 12.7 MB | 345 |
| trades | default | 56 | 0 | | | |
| transfers | blob | 859 | **739** | 103,783 | 15.0 MB | 834 |
| transfers | default | 30 | 3 | 117 | 19 KB | 4 |

```sql
SELECT now() AS ts, table, disk_name, count() AS parts, countIf(bytes_on_disk < 10485760) AS parts_lt_10mib, sumIf(bytes_on_disk, bytes_on_disk < 10485760) AS bytes_lt_10mib, sumIf(rows, bytes_on_disk < 10485760) AS rows_lt_10mib, countIf(bytes_on_disk > 1073741824) AS parts_gt_1gib, sumIf(bytes_on_disk, bytes_on_disk > 1073741824) AS bytes_gt_1gib, sumIf(rows, bytes_on_disk > 1073741824) AS rows_gt_1gib, max(bytes_on_disk) AS max_part_bytes, quantileExact(0.5)(bytes_on_disk) AS median_part_bytes FROM system.parts WHERE database='pulse' AND table IN ('trades','transfers','candles_1s','candles_1m','trader_pnl_daily','holder_state','trades_unpriced') AND active GROUP BY table, disk_name ORDER BY table, disk_name
```
| table | disk | parts | parts < 10 MiB | bytes in them | rows in them | parts > 1 GiB | bytes in them | rows in them | max part | median part |
|---|---|---|---|---|---|---|---|---|---|---|
| trades | blob | 1,365 | **1,067 (78 %)** | 421 MB | 2.50 M | 23 | 60.1 GB (43 %) | 346.8 M | 3.92 GB | **48.7 KB** |
| trades | default | 303 | 98 (32 %) | 288 MB | 1.62 M | 47 | 111.3 GB (77 %) | 644.2 M | 3.64 GB | 74.1 MB |
| transfers | blob | 1,940 | **1,784 (92 %)** | 1.93 GB | 17.9 M | 13 | 18.2 GB (49 %) | 169.5 M | 1.60 GB | 102.6 KB |
| transfers | default | 94 | 68 | 97 MB | 0.92 M | 0 | | | 237 MB | 1.3 MB |
| candles_1m | default | 628 | **493** | 879 MB | 12.0 M | 0 | | | 69.5 MB | 1.03 MB |
| candles_1s | default | 169 | 68 | 169 MB | 2.37 M | 0 | | | 522 MB | 22.9 MB |
| trader_pnl_daily | default | 22 | 6 | 13 MB | | 4 | 8.52 GB | 113 M | 2.75 GB | 72.9 MB |
| holder_state | default | 16 | 4 | 11 MB | | 3 | 5.85 GB | 100.5 M | 2.46 GB | 438 MB |
| trades_unpriced | default | 117 | 69 | 133 MB | 1.33 M | 0 | | | 128 MB | 6.2 MB |
- trades on blob: 1,067 of 1,365 parts are < 10 MiB and together hold 0.29 % of blob trades rows; 23 parts > 1 GiB hold 40 % of blob rows. Median blob part is 48.7 KB (= one history-walk insert).

### 3.4 Partitions straddling both disks (ts 14:18:49)
```sql
SELECT now() AS ts, table, count() AS straddling_partitions, groupArray(partition_id) AS ids FROM (SELECT table, partition_id, uniqExact(disk_name) AS d FROM system.parts WHERE database='pulse' AND table IN ('trades','transfers','wallet_transfers') AND active GROUP BY table, partition_id HAVING d > 1) GROUP BY table
```
- trades: **11 partitions straddle** (20260806 .. 20260816 inclusive, i.e. every day in the TTL-move window between 45 and 55 days old). transfers: 0 (TTL 30 d; 20260831 fully on default, 20260830 fully on blob). wallet_transfers: 0.
- The straddling band is exactly where TTL `TO VOLUME 'cold'` moves parts one-by-one as each part's max block_time crosses 60 d (`ttl_only_drop_parts` does not apply to MOVE); a mint-scoped read of any of those 11 days touches both disks.

### 3.5 Parts-per-partition distribution (ts 14:18:49)
```sql
SELECT now() AS ts, table, count() AS partitions, min(p) AS min_parts, quantileExact(0.5)(p) AS median_parts, quantileExact(0.9)(p) AS p90_parts, max(p) AS max_parts, sum(p) AS total_parts FROM (SELECT table, partition_id, count() AS p FROM system.parts WHERE database IN ('pulse','ops') AND active GROUP BY table, partition_id) GROUP BY table HAVING partitions > 1 ORDER BY max_parts DESC
```
| table | partitions | min | median | p90 | max | total parts |
|---|---|---|---|---|---|---|
| transfers | 889 | 1 | 1 | 2 | 321 | 2,032 |
| trades | 496 | 1 | 1 | 8 | 293 | 1,667 |
| trader_pnl_daily | 2 | 9 | 16 | 16 | 16 | 25 |
| mint_daily | 19 | 1 | 1 | 11 | 12 | 47 |
| candles_1s | 32 | 1 | 5 | 8 | 12 | 167 |
| trades_unpriced | 30 | 1 | 4 | 8 | 9 | 117 |
| candles_1m | 366 | 1 | 1 | 4 | 8 | 631 |
| programs_undecoded | 6 | 2 | 6 | 6 | 6 | 30 |
| txs_undecodable | 10 | 1 | 3 | 5 | 5 | 29 |
| shed_ranges | 3 | 1 | 2 | 5 | 5 | 8 |
| slot_expected | 22 | 2 | 2 | 3 | 4 | 49 |
| wallet_transfers | 62 | 1 | 1 | 2 | 3 | 82 |
(partition counts differ slightly from 2.2 because inserts in the 14 min between samples created 20260930 partitions; part counts are live.)

### 3.6 system.part_log — last 24 h per table (ts 2026-09-30 14:18:49)
```sql
SELECT now() AS ts, table, countIf(event_type='NewPart') AS new_parts, countIf(event_type='MergeParts') AS merge_parts, countIf(event_type='MutatePart') AS mutate_parts, countIf(event_type='RemovePart') AS remove_parts, countIf(event_type='DownloadPart') AS download_parts, countIf(event_type='MovePart') AS move_parts, sumIf(size_in_bytes, event_type='NewPart') AS inserted_bytes, sumIf(size_in_bytes, event_type='MergeParts') AS merged_bytes, round(sumIf(size_in_bytes, event_type='MergeParts')/greatest(sumIf(size_in_bytes, event_type='NewPart'),1),2) AS merged_over_inserted, sumIf(rows, event_type='NewPart') AS inserted_rows, sumIf(rows, event_type='MergeParts') AS merged_rows, maxIf(duration_ms, event_type='MergeParts') AS max_merge_ms, quantileIf(0.5)(duration_ms, event_type='MergeParts') AS p50_merge_ms, countIf(error != 0) AS errors FROM system.part_log WHERE event_time >= now() - INTERVAL 24 HOUR AND database='pulse' GROUP BY table ORDER BY new_parts DESC
```
| table | NewPart | MergeParts | MutatePart | RemovePart | MovePart | inserted bytes | merged bytes written | merged/inserted | inserted rows | merged rows | max merge ms | p50 merge ms | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| candles_1m | 39,021 | 16,023 | **29,747** | 86,627 | 0 | 4.07 GB | 21.24 GB | 5.2 | 53.5 M | 261 M | 1,065 | 23 | 1 |
| candles_1s | 37,571 | 14,047 | 8,150 | 60,666 | 0 | 1.00 GB | 14.13 GB | 14.2 | 11.3 M | 195 M | 4,189 | 24 | 0 |
| mint_price_summary | 37,540 | 17,460 | 0 | 55,515 | 0 | 242 MB | 13.62 GB | **56.2** | 3.9 M | 235 M | 135 | 7 | 0 |
| **trades** | **37,524** | 10,401 | 0 | 48,348 | 0 | 4.59 GB | **30.66 GB** | 6.7 | 19.6 M | 145.6 M | **21,726** | 18 | 0 |
| trader_pnl_daily | 37,493 | 15,069 | 0 | 53,037 | 0 | 1.36 GB | 18.33 GB | 13.5 | 16.9 M | 248 M | 2,096 | 14 | 0 |
| mint_daily | 37,493 | 13,281 | 0 | 51,297 | 0 | 1.12 GB | 13.86 GB | 12.4 | 3.9 M | 48.9 M | 737 | 16 | 0 |
| trades_unpriced | 18,922 | 8,362 | 0 | 27,235 | 0 | 202 MB | 11.80 GB | 58.5 | 1.08 M | 113 M | 778 | 28 | **28** |
| transfers | 18,039 | 4,162 | 0 | 22,162 | **37** | 578 MB | 5.71 GB | 9.9 | 6.69 M | 69 M | 1,264 | 19 | 0 |
| quote_price_log | 17,877 | 12,623 | 0 | 30,511 | 0 | 70 MB | 14.32 GB | **203.6** | 0.81 M | 613 M | 612 | 34 | 2 |
| holder_book_meta | 17,871 | 13,597 | 0 | 31,470 | 0 | 57 MB | 15.87 GB | **279.7** | 0.48 M | 262 M | 542 | 13 | 0 |
| token_card | 17,788 | 7,790 | 0 | 25,575 | 0 | 128 MB | 7.14 GB | 55.6 | 0.21 M | 29 M | 1,252 | 17 | 1 |
| holder_state | 17,566 | 4,907 | 0 | 22,463 | 0 | 2.22 GB | 10.77 GB | 4.9 | 38.9 M | 187 M | 5,308 | 17 | 0 |
| pools | 17,452 | 3,370 | 0 | 20,805 | 0 | 515 MB | 3.88 GB | 7.5 | 5.06 M | 42 M | 554 | 13 | 5 |
| slot_expected | 17,250 | 15,557 | 0 | 32,798 | 0 | 21 MB | 14.77 GB | **700.8** | 0.32 M | **1,127 M** | 324 | 16 | 0 |
| creates | 16,963 | 11,590 | 0 | 28,556 | 0 | 59 MB | 11.25 GB | 191.9 | 60 k | 38 M | 507 | 14 | 0 |
| **watermark** | **16,536** | 3,307 | 0 | 19,830 | 0 | 15.8 MB | 3.3 MB | 0.2 | 16,536 | 6,614 | 49 | 3 | 0 |
| cohorts | 12,389 | 3,440 | 0 | 15,808 | 0 | 1.52 GB | 5.60 GB | 3.7 | 0.16 M | 1.05 M | 1,432 | 10 | 0 |
| fee_claims | 9,574 | 6,763 | 0 | 16,376 | 0 | 21 MB | 6.13 GB | 287.8 | 39 k | 63 M | 94 | 10 | 0 |
| wallet_links | 6,061 | 4,084 | 0 | 10,072 | 0 | 12 MB | 2.53 GB | 217.8 | 74 k | 28.5 M | 608 | 7 | 0 |
| coverage | 6,028 | 5,003 | 0 | 10,939 | 0 | 8 MB | 4.15 GB | 514.1 | 45 k | 66.5 M | 83 | 8 | 0 |
| exec_fee_inflated | 5,436 | 5,076 | 0 | 10,576 | 0 | 7 MB | 4.12 GB | 594.8 | 27 k | 77 M | 116 | 13 | 0 |
| graduations | 4,689 | 4,200 | 0 | 8,867 | 0 | 5 MB | 1.94 GB | 388.6 | 5 k | 13 M | 58 | 6 | 0 |
| shed_ranges | 4,319 | 4,319 | 0 | 8,638 | 0 | 4 MB | 1.27 GB | 290.1 | 15 k | 69 M | 74 | 7 | 0 |
| ingest_breaks | 3,782 | 920 | 0 | 4,692 | 0 | 5 MB | 84 MB | 15.4 | 24 k | 2.3 M | 106 | 4 | 0 |
| dex_checked | 3,614 | 1,190 | 0 | 4,845 | 0 | 3 MB | 1.24 GB | 436.6 | 14 k | 34 M | 136 | 7 | 0 |
| holder_snapshots | 2,071 | 1,672 | 0 | 3,742 | 0 | 5 MB | 1.33 GB | 261.5 | 5 k | 2.1 M | 312 | 9 | 0 |
| **txs_undecodable** | 1,440 | 996 | **142,041** | **143,820** | 0 | 3 MB | 570 MB | 171.8 | 3 k | 1.2 M | 166 | 8 | 0 |
| programs_undecoded | 1,439 | 296 | 0 | 1,729 | 0 | 82 MB | 426 MB | 5.2 | 0.36 M | 2.3 M | 222 | 17 | 0 |
| venue_reconciler_price_events | 971 | 971 | 0 | 1,936 | 0 | 1.2 MB | 896 MB | **733.1** | 971 | 16 M | 82 | 16 | 0 |
| candles_1m_backfill_ledger 992 / holder_book 889 / trade_key_breaks 465 / candle_day_trust 336 / creator_launch_history 285 / dex_orders 181 / wallet_transfers 130 / token_boosts 68 / candle_repair_queue 39 / 5 tables ≤ 5 | | | | | | | | | | | | | |
| **total pulse, 24 h** | **~495,000 NewPart** | ~219,000 merges | 179,938 mutate-part visits | ~1.0 M RemovePart | 37 | 17.9 GB | **~254 GB** | **14.2** | | | | | 37 |
- The 3 MVs on trades + 2 chained on candles_1s fire once per trades insert: NewPart counts for candles_1s / mint_price_summary / trades / trader_pnl_daily / mint_daily are all 37.5 k ± 30 (= **one trades INSERT every 2.3 s on average over the last 24 h**, dropping to one per 4.2 s after 09-29 22:00, see 3.8). candles_1m gets 39 k = the MV feed + backfill inserts.
- `watermark` (6 rows) receives **16,536 inserts/day** (one per 5.2 s) and makes 3,307 merges/day; `slot_expected` merges rewrite 1.13 G rows/day (700x its insert volume) because it is a 22-partition RMT with 17 k tiny inserts/day; `holder_book_meta`, `coverage`, `exec_fee_inflated`, `fee_claims`, `venue_reconciler_price_events`, `quote_price_log`, `creates`, `dex_checked`, `graduations`, `wallet_links` each rewrite 190x-730x their inserted bytes per day (small single-partition RMTs receiving thousands of tiny inserts). These 10 tables together write **~72 GB/day of merge output for 0.25 GB/day of inserts**.
- Merge-write per day: pulse tables re-write **~254 GB/day** (sum of merged_bytes) for 17.9 GB/day of inserted bytes = 14.2x write amplification; trades alone writes 30.7 GB/day of merge output for 4.6 GB inserted (6.7x).

### 3.7 system.part_log — last 7 d per table, top 20 by NewPart (ts 14:20:02)
```sql
SELECT now() AS ts, table, countIf(event_type='NewPart') AS new_parts, countIf(event_type='MergeParts') AS merge_parts, countIf(event_type='MutatePart') AS mutate_parts, countIf(event_type='RemovePart') AS remove_parts, countIf(event_type='DownloadPart') AS download_parts, countIf(event_type='MovePart') AS move_parts, sumIf(size_in_bytes, event_type='NewPart') AS inserted_bytes, sumIf(size_in_bytes, event_type='MergeParts') AS merged_bytes, round(sumIf(size_in_bytes, event_type='MergeParts')/greatest(sumIf(size_in_bytes, event_type='NewPart'),1),2) AS merged_over_inserted, sumIf(rows, event_type='NewPart') AS inserted_rows, sumIf(rows, event_type='MergeParts') AS merged_rows, maxIf(duration_ms, event_type='MergeParts') AS max_merge_ms, countIf(error != 0) AS errors, min(event_time) AS oldest FROM system.part_log WHERE event_time >= now() - INTERVAL 7 DAY AND database='pulse' GROUP BY table ORDER BY new_parts DESC LIMIT 20
```
(part_log retention is 7 d; oldest row 2026-09-24 00:00:00, so this window is 6.6 days.)
| table | NewPart | MergeParts | MutatePart | MovePart | inserted bytes | merged bytes | merged/ins | inserted rows | merged rows | max merge ms | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|
| candles_1m | 316,103 | 155,493 | **561,664** | 0 | 10.9 GB | 184.2 GB | 17.0 | 130 M | 2.20 G | 1,147 | 4 |
| candles_1s | 313,271 | 138,820 | 149,828 | 0 | 10.4 GB | 147.7 GB | 14.2 | 126 M | 1.99 G | 12,312 | 0 |
| mint_price_summary | 312,591 | 194,595 | 0 | 0 | 1.5 GB | 203.8 GB | 133.1 | 24 M | 3.51 G | 483 | 0 |
| trades | 312,378 | 95,505 | 0 | 0 | 26.3 GB | 209.0 GB | 7.9 | 119.4 M | 1.07 G | **32,984** | 0 |
| trader_pnl_daily | 311,698 | 151,487 | 0 | 0 | 8.3 GB | 184.2 GB | 22.3 | 100 M | 2.49 G | 13,677 | 0 |
| mint_daily | 311,698 | 126,118 | 0 | 0 | 7.0 GB | 125.8 GB | 18.0 | 24 M | 443 M | 1,258 | 0 |
| trades_unpriced | 139,887 | 51,170 | 0 | 0 | 1.7 GB | 65.3 GB | 38.3 | 10.6 M | 636 M | 1,248 | 28 |
| holder_book_meta | 117,718 | 92,263 | 0 | 0 | 352 MB | 92.9 GB | 264.2 | 2.8 M | 1.54 G | 542 | 0 |
| token_card | 116,393 | 55,057 | 0 | 0 | 881 MB | 53.2 GB | 60.3 | 1.9 M | 222 M | 2,026 | 1 |
| holder_state | 115,115 | 32,082 | 0 | 0 | 17.2 GB | 70.7 GB | 4.1 | 302 M | 1.22 G | 10,162 | 0 |
| pools | 114,628 | 24,942 | 0 | 0 | 3.0 GB | 33.9 GB | 11.4 | 29.5 M | 365 M | 554 | 5 |
| slot_expected | 113,771 | 102,768 | 0 | 0 | 139 MB | 100.5 GB | **722.2** | 2.1 M | **7.67 G** | 324 | 0 |
| creates | 107,472 | 72,561 | 0 | 0 | 479 MB | 65.4 GB | 136.7 | 0.97 M | 220 M | 4,478 | 0 |
| cohorts | 75,725 | 21,713 | 0 | 0 | 8.6 GB | 34.6 GB | 4.1 | 0.9 M | 13.5 M | 7,946 | 0 |
| watermark | 74,934 | 15,173 | 0 | 0 | 72 MB | 15 MB | 0.2 | 74,934 | 29 k | 96 | 0 |
| quote_price_log | 74,084 | 55,921 | 0 | 0 | 246 MB | 61.2 GB | 248.5 | 2.4 M | 2.54 G | 612 | 2 |
| fee_claims | 63,516 | 46,998 | 0 | 0 | 143 MB | 44.1 GB | 307.8 | 0.27 M | 447 M | 312 | 0 |
| transfers | 56,090 | 13,901 | 0 | **755** | 4.0 GB | 19.4 GB | 4.8 | 39 M | 213 M | 2,950 | 0 |
| exec_fee_inflated | 53,636 | 44,531 | 0 | 0 | 64 MB | 36.9 GB | 573.8 | 0.19 M | 686 M | 247 | 0 |
| coverage | 49,585 | 38,699 | 0 | 0 | 61 MB | 35.4 GB | 582.6 | 0.28 M | 565 M | 129 | 0 |
- Over 6.6 d: trades inserted 119.4 M rows in 312,378 parts = **382 rows per insert on average** (26.3 GB inserted, 209 GB merge-rewritten). Transfers: 755 MovePart events (TTL moves to blob), 0 DownloadPart (no fetches, no replicas).

### 3.8 NewPart cadence per day (7 d) and per hour for trades (48 h) (ts 14:20:02)
```sql
SELECT now() AS ts, toDate(event_time) AS d, countIf(event_type='NewPart') AS new_parts_all, countIf(event_type='NewPart' AND table='trades') AS new_parts_trades, countIf(event_type='MergeParts') AS merges_all, countIf(event_type='MergeParts' AND table='trades') AS merges_trades, sumIf(size_in_bytes, event_type='MergeParts') AS merged_bytes_all, sumIf(size_in_bytes, event_type='MergeParts' AND table='trades') AS merged_bytes_trades, sumIf(size_in_bytes, event_type='NewPart') AS inserted_bytes_all, countIf(error != 0) AS errors, countIf(event_type='MutatePart') AS mutations FROM system.part_log WHERE event_time >= now() - INTERVAL 8 DAY AND database='pulse' GROUP BY d ORDER BY d
```
| day | NewPart all pulse | NewPart trades | merges all | merges trades | merged bytes all | merged bytes trades | inserted bytes all | MutatePart | errors |
|---|---|---|---|---|---|---|---|---|---|
| 09-24 | 293,603 | 17,745 | 136,235 | 3,797 | 156.1 GB | 22.7 GB | 11.0 GB | 0 | 0 |
| 09-25 | 304,316 | 18,992 | 138,493 | 4,062 | 160.5 GB | 16.4 GB | 11.7 GB | 0 | 0 |
| 09-26 | 458,425 | 40,142 | 218,658 | 12,394 | 248.0 GB | 29.1 GB | 18.2 GB | 29,262 | 3 |
| 09-27 | **698,417** | **76,667** | 381,949 | 26,834 | **425.5 GB** | 43.5 GB | 16.9 GB | 289,055 | 0 |
| 09-28 | **702,417** | **76,609** | 361,955 | 24,022 | 417.1 GB | 46.4 GB | 17.5 GB | 401,008 | 0 |
| 09-29 | 665,050 | 70,037 | 324,356 | 21,829 | 339.0 GB | 39.1 GB | 19.4 GB | 329,470 | 36 |
| 09-30 (to 14:20) | 216,224 | 12,186 | 93,175 | 2,567 | 108.8 GB | 11.8 GB | 7.7 GB | 86,593 | 1 |
- The **09-26..09-29 regression is real and 4x**: trades NewPart went 17.7 k-19 k/day (09-24/25) → 40 k (09-26, onset mid-day) → 76.7 k/day (09-27/28), and total pulse NewPart 294 k → 702 k/day; merge write volume 156 GB → 425 GB/day. MutatePart went from 0 to 289 k-401 k/day on the same days (candles_1m/1s lightweight deletes + txs_undecodable redrive UPDATEs, see 3.9).

```sql
SELECT now() AS ts, toStartOfHour(event_time) AS h, countIf(event_type='NewPart') AS new_parts, sumIf(rows, event_type='NewPart') AS inserted_rows, countIf(event_type='MergeParts') AS merges, sumIf(size_in_bytes, event_type='MergeParts') AS merged_bytes, maxIf(duration_ms, event_type='MergeParts') AS max_merge_ms, countIf(error != 0) AS errors FROM system.part_log WHERE event_time >= now() - INTERVAL 48 HOUR AND database='pulse' AND table='trades' GROUP BY h ORDER BY h
```
| hour (UTC) | trades NewPart | inserted rows | rows/part | merges | merged bytes | max merge ms |
|---|---|---|---|---|---|---|
| 09-28 14:00 (partial) | 2,100 | 700,319 | 333 | 569 | 1.20 GB | 2,446 |
| 09-28 15:00 .. 09-29 20:00 (30 h) | **2,692 - 3,548 per hour** (mean ~3,150) | 523 k - 1,075 k per hour | **170 - 320** | 814 - 1,206 | 1.03 - 3.47 GB | 21,726 max (09-29 17:00) |
| 09-29 21:00 | 1,854 | 998,831 | 539 | 517 | 2.61 GB | 15,861 |
| 09-29 22:00 | 1,548 | 1,004,415 | 649 | 391 | 1.27 GB | 2,549 |
| 09-29 23:00 | 919 | 872,735 | 950 | 209 | 863 MB | 734 |
| 09-30 00:00 .. 13:00 (14 h) | **803 - 922 per hour** (mean ~850) | 639 k - 949 k per hour | **780 - 1,080** | 165 - 193 | 0.59 - 1.23 GB | 3,896 max |
| 09-30 14:00 (20 min) | 300 | 297,645 | 992 | 65 | 575 MB | 2,435 |
- The regression ended between **09-29 21:00 and 23:00 UTC**: same row rate (~750 k-1 M rows/h), but 3.7x fewer parts (~850/h vs ~3,150/h), 5.5x fewer merges/h, 2-3x less merge write. At the pre-fix rate the writer flushed every ~1.1 s with ~250 rows; after the fix every ~4.2 s with ~900 rows. Before 09-26 (from 3.8 daily: 17.7 k/day = 740/h) the cadence was the same as after the fix.

### 3.9 Errors in part_log (7 d), mutations, merges now (ts 14:20:21)
```sql
SELECT now() AS ts, table, event_type, error, substring(exception, 1, 160) AS exc, count() AS n, min(event_time) AS first_t, max(event_time) AS last_t FROM system.part_log WHERE event_time >= now() - INTERVAL 7 DAY AND error != 0 GROUP BY table, event_type, error, exc ORDER BY n DESC LIMIT 30
```
| table | event | code | exception | n | when |
|---|---|---|---|---|---|
| trades_unpriced | MergeParts | 241 | Memory limit (total) exceeded: would use 20.31 GiB (attempt to allocate chunk of 4.69 MB), maximum: **18.63 GiB**. OvercommitTracker | **28** | all at **2026-09-29 20:41:18** |
| pools | MergeParts | 241 | same, would use 20.32 GiB | 5 | 09-29 20:41:18 |
| quote_price_log | MergeParts | 241 | same | 2 | 09-29 20:41:18 |
| token_card | MergeParts | 241 | same | 1 | 09-29 20:41:18 |
| candles_1m | MergeParts | 236 | Cancelled merging parts (ABORTED) | 4 | 09-26 14:04 → 09-30 07:17 (one per lightweight-delete mutation collision) |
- **All 36 MEMORY_LIMIT_EXCEEDED merge failures in the 7-day window happened in the same second (2026-09-29 20:41:18)** = one server-wide memory spike (total 20.3 GiB vs the 18.63 GiB cap) that aborted 36 concurrently running small merges. It is not a 36/day steady rate: 0 on 09-24, 25, 27, 28; 3 (ABORTED) on 09-26; 1 on 09-30. system.errors MEMORY_LIMIT_EXCEEDED = 3,087 since 08-26 (87.5/day) and QueryMemoryLimitExceeded = 3,087 → those are **query** memory-limit failures (default profile 4 GB / user 12 GB), not merge failures.

```sql
SELECT now() AS ts, database, table, is_done, count() AS n, min(create_time) AS oldest_create, max(create_time) AS newest_create, anyIf(latest_failed_part, latest_failed_part != '') AS a_failed_part, anyIf(substring(latest_fail_reason,1,120), latest_fail_reason != '') AS a_fail_reason, countIf(latest_fail_reason != '') AS with_fail_reason, sum(parts_to_do) AS parts_to_do FROM system.mutations GROUP BY database, table, is_done ORDER BY n DESC
```
```sql
SELECT now() AS ts, table, substring(replaceRegexpAll(command, '[0-9A-Za-z]{30,}', 'X'), 1, 140) AS cmd_shape, count() AS n, min(create_time) AS first_t, max(create_time) AS last_t FROM system.mutations WHERE database='pulse' GROUP BY table, cmd_shape ORDER BY n DESC LIMIT 20
```
- **0 pending mutations** (all is_done = 1, parts_to_do 0, no failed parts, no fail reasons). `finished_mutations_to_keep` = 100 per table, so the table shows at most 100 per table:
  - `candles_1m`: 100 finished `UPDATE _row_exists = 0 WHERE mint IN ('..' x N)` (lightweight DELETE by mint list) between 09-29 10:21 and 17:56 (7.6 h → the retained 100 are only the tail; part_log shows 561 k MutatePart visits in 6.6 d for candles_1m and 150 k for candles_1s). `candles_1s`: identical 100, same window.
  - `txs_undecodable`: 100 finished in **21.5 minutes** (13:55:32 → 14:17:04, i.e. **~4.7 mutations/min ≈ 6,700/day**), all `UPDATE redriven_at = now64(3), redrive_outcome = 'still_undecodable' | 'claimed:<uuid>' WHERE venue = '<v>' AND window_start = fromUnixTimestamp64Milli(...)` — one ALTER UPDATE per (venue, window) redrive attempt; per part_log that is 142,041 MutatePart visits/day over ~29 active parts (each mutation rewrites every part of the table that the WHERE can't prune: 142 k / 6.7 k ≈ 21 parts touched per mutation).
  - `mint_daily` / `mint_daily_backfill_ledger`: 35 each, `DELETE WHERE day = ...` (08-14 .. 08-26 rebuild boots). `trades` and `transfers`: 1 each from 2026-06-21. `creates` 1 (08-19).

```sql
SELECT now() AS ts, database, table, merge_type, merge_algorithm, is_mutation, round(progress,3) AS progress, elapsed, num_parts, formatReadableSize(total_size_bytes_compressed) AS size, rows_read, rows_written, formatReadableSize(memory_usage) AS mem, result_part_name FROM system.merges ORDER BY elapsed DESC
```
- **0 merges running** at 14:20:21 (also 0 at 14:01 in 1.4). With ~2.5 merges/s (219 k/day) of median 18 ms the pool is mostly idle between bursts; long trades merges (max 33 s / 21.7 s) are the exception.

### 3.10 Column sizes (ts 14:20:35)
```sql
SELECT now() AS ts, pc.column AS column, sum(pc.column_data_compressed_bytes) AS compressed, sum(pc.column_data_uncompressed_bytes) AS uncompressed, round(sum(pc.column_data_uncompressed_bytes)/greatest(sum(pc.column_data_compressed_bytes),1),2) AS ratio, round(100*sum(pc.column_data_compressed_bytes)/(SELECT sum(column_data_compressed_bytes) FROM system.parts_columns WHERE database='pulse' AND table='trades' AND active),2) AS share_pct, any(c.compression_codec) AS codec, any(c.type) AS type FROM system.parts_columns pc LEFT JOIN system.columns c ON c.database=pc.database AND c.table=pc.table AND c.name=pc.column WHERE pc.database='pulse' AND pc.table='trades' AND pc.active GROUP BY pc.column ORDER BY compressed DESC
```
**pulse.trades — all 44 columns, both disks** (total column-data compressed = 303.3 GB; `uncompressed` reveals in how many rows the column physically exists: 14.05 GB / 8 B = 1.757 G rows for original columns)
| column | type | codec | compressed | uncompressed | ratio | share |
|---|---|---|---|---|---|---|
| **signature** | String | none (LZ4 default) | **153.33 GB** | 156.01 GB | **1.02** | **50.55 %** |
| **trader** | String | none | **58.40 GB** | 78.58 GB | 1.35 | **19.25 %** |
| mint | String | none | 13.02 GB | 78.87 GB | 6.06 | 4.29 % |
| token_amount_raw | UInt64 | none | 12.94 GB | 14.05 GB | 1.09 | 4.27 % |
| real_sol_reserves | UInt64 | none | 12.69 GB | 14.05 GB | 1.11 | 4.18 % |
| real_token_reserves | UInt64 | none | 11.76 GB | 14.05 GB | 1.19 | 3.88 % |
| sol_amount_lamports | UInt64 | none | 10.39 GB | 14.05 GB | 1.35 | 3.43 % |
| virtual_sol_reserves | UInt64 | none | 6.40 GB | 14.05 GB | 2.20 | 2.11 % |
| virtual_token_reserves | UInt64 | none | 5.37 GB | 14.04 GB | 2.62 | 1.77 % |
| fee_lamports | UInt64 | none | 4.37 GB | 14.05 GB | 3.22 | 1.44 % |
| creator | String | none | 2.53 GB | 16.46 GB | 6.52 | 0.83 % |
| event_index | Int32 | none | 1.72 GB | 6.72 GB | 3.89 | 0.57 % |
| buyback_fee_lamports | UInt64 | none | 1.64 GB | 13.50 GB | 8.24 | 0.54 % |
| creator_fee_lamports | UInt64 | none | 1.47 GB | 9.43 GB | 6.43 | 0.48 % |
| pool | String | none | 1.15 GB | 6.95 GB | 6.02 | 0.38 % |
| ix_name | LowCardinality(String) | none | 1.09 GB | 1.76 GB | 1.62 | 0.36 % |
| ingest_time | DateTime64(3) | none | 1.04 GB | 14.05 GB | 13.5 | 0.34 % |
| side | LC(String) | none | 865 MB | 1.76 GB | 2.04 | 0.29 % |
| network_fee_lamports | UInt64 | none | 683 MB | 3.25 GB | 4.76 | 0.23 % |
| venue | LC(String) | none | 594 MB | 1.76 GB | 2.97 | 0.20 % |
| block_time | DateTime64(3) | **DoubleDelta, ZSTD(1)** | 298 MB | 14.05 GB | 47.1 | 0.10 % |
| slot | UInt64 | none | 287 MB | 14.05 GB | 49.0 | 0.09 % |
| token_decimals | UInt8 | none | 238 MB | 1.15 GB | 4.85 | 0.08 % |
| counted_tip_lamports | UInt64 | none | 194 MB | 3.17 GB | 16.4 | 0.06 % |
| is_mayhem | UInt8 | none | 134 MB | 376 MB | 2.80 | 0.04 % |
| router_fee_gross_lamports | UInt64 | none | 133 MB | 2.74 GB | 20.6 | 0.04 % |
| pre_price_sol | Float64 | none | 119 MB | **170 MB** (= 21.3 M rows only) | 1.43 | 0.04 % |
| post_price_sol | Float64 | none | 113 MB | **170 MB** (21.3 M rows) | 1.51 | 0.04 % |
| writer_epoch | UInt64 | none | 65 MB | 12.99 GB (1.62 G rows) | 200 | 0.02 % |
| tx_index | UInt32 | none | 45 MB | 85 MB (21.3 M rows) | 1.90 | 0.01 % |
| token_decimals_source | LC(String) | none | 44 MB | 885 MB | 20.1 | 0.01 % |
| token_decimals_authority | UInt8 | none | 40 MB | 100 MB (100 M rows) | 2.49 | 0.01 % |
| quote_real_reserve_raw | UInt128 | none | 27 MB | 1.02 GB (64 M rows) | 37.6 | 0.01 % |
| quote_amount_raw / quote_usd / quote_virtual_reserve_raw | UInt64 / Float64 / UInt128 | none | 23 / 22 / 21 MB | 511 MB / 511 MB / 826 MB (64 M rows) | 22-40 | 0.01 % |
| quote_path / quote_mint | String | none | 16 / 16 MB | 188 MB | 11.8 | 0.01 % |
| quote_trust | LC(String) | none | 11 MB | 128 MB | 12.0 | 0 |
| sol_usd | Float64 | none | 9 MB | 511 MB | 54.8 | 0 |
| token_decimals_known | UInt8 | none | 8.6 MB | 100 MB | 11.7 | 0 |
| quote_decimals | UInt8 | none | 6 MB | 66 MB | 10.7 | 0 |
| ohlc_main | UInt8 | none | 1.7 MB | 21 MB (21.3 M rows) | 12.5 | 0 |
| ohlc_side_pool | UInt8 | none | 187 KB | 2.2 MB (2.2 M rows) | 11.9 | 0 |
- `signature` + `trader` = **69.8 % of trades bytes**, both uncompressed-equivalent (1.02x / 1.35x) because they are base58 strings under LZ4 with no codec. `mint` compresses 6x only because the ORDER BY (slot, ...) clusters consecutive trades of the same mint poorly but LZ4 finds repeats within 8k-row granules.
- The five UInt64 reserve/amount columns (token_amount_raw, real_*_reserves, sol_amount_lamports, virtual_*) = 59.6 GB = 19.6 %; all near 1.1-2.6x under LZ4 (no Delta/T64/Gorilla codec).
- Columns added by ALTER after the table was created are **physically present only in parts merged/written after the ALTER**: `pre_price_sol`, `post_price_sol`, `tx_index`, `ohlc_main` exist in **21.3 M rows (1.2 % of the table)**; `ohlc_side_pool` in 2.2 M rows (0.13 %); quote_* in 64 M rows (3.6 %); `token_decimals_*` in 100 M rows (5.7 %). Every read of those columns on older parts materializes the DEFAULT. Because cold-volume parts have `prefer_not_to_merge = 1`, blob parts will never receive these columns.

```sql
SELECT * FROM (SELECT now() AS ts, table, column, sum(column_data_compressed_bytes) AS compressed, sum(column_data_uncompressed_bytes) AS uncompressed, round(sum(column_data_uncompressed_bytes)/greatest(sum(column_data_compressed_bytes),1),2) AS ratio, round(100*sum(column_data_compressed_bytes)/sum(sum(column_data_compressed_bytes)) OVER (PARTITION BY table),2) AS share_pct, row_number() OVER (PARTITION BY table ORDER BY sum(column_data_compressed_bytes) DESC) AS rn FROM system.parts_columns WHERE database='pulse' AND table IN ('transfers','candles_1s','candles_1m','trader_pnl_daily','holder_state','creates','cohorts','mint_daily') AND active GROUP BY table, column) WHERE rn <= 12 ORDER BY table, rn
```
| table | top columns (compressed, ratio, share) |
|---|---|
| transfers (39.8 GB) | **signature 26.12 GB (1.26x, 65.6 %)**, to_owner 6.21 GB (2.6x, 15.6 %), from_owner 4.64 GB (3.6x, 11.7 %), amount_raw 1.81 GB (1.65x, 4.5 %), slot 432 MB (6.9x), event_index 262 MB, block_time 124 MB (24x, has codec), mint 110 MB (**151.7x**, ORDER BY mint-first), ingest_time 98 MB, kind 5.5 MB, venue 1.8 MB, source 0.3 MB |
| candles_1s (13.8 GB) | close 3.26 GB (1.3x, 23.6 %), open 3.26 GB (23.6 %) [AggregateFunction(argMin/argMax, Float64, Tuple(UInt64,Int32)) states = 24 B/row each], high 1.54 GB (1.0x), low 1.54 GB (1.0x), vol_token 1.53 GB (1.01x), vol_sol 1.50 GB, buys 340 MB (4.5x), sells 305 MB, trades 291 MB, mint 151 MB (57x), ts 111 MB (6.9x), `_row_exists` 284 KB (lightweight-delete mask present) |
| candles_1m (5.0 GB) | close 1.03 GB (1.46x, 20.5 %), open 1.02 GB (20.5 %), vol_token 540 MB (1.01x), vol_sol 538 MB, high 536 MB (1.02x), low 521 MB, mint 311 MB (9.9x), trades / sells / buys 140 / 140 / 138 MB (3.9x), ts 81 MB, `_row_exists` 66 KB |
| trader_pnl_daily (11.0 GB) | **trader 6.23 GB (1.06x, 56.5 %)**, buy_tokens_raw 921 MB (1.28x), sell_tokens_raw 857 MB, sell_lamports 731 MB, buy_lamports 672 MB, last_trade 466 MB (1.26x), first_trade 463 MB, buys 236 MB (5x), sells 233 MB, mint 164 MB (40x), day 50 MB |
| holder_state (9.4 GB) | **owner 7.27 GB (1.00x, 77.4 %)**, ver 675 MB (1.9x), balance_raw 620 MB (2.1x), slot 385 MB (3.4x), ingest_time 289 MB, mint 77 MB (94.7x), boot_epoch 52 MB, source 24 MB, writer_epoch 1.3 KB |
| creates (980 MB data) | signature 358 MB (1.00x, 36.6 %), mint 174 MB (1.07x), creator 164 MB (1.13x), uri 161 MB (1.65x), name 46 MB, symbol 24 MB, block_time 21 MB, slot 19 MB, ingest_time 11 MB, venue 1.4 MB |
| cohorts (2.22 GB) | **bundlers 1.28 GB (1.04x, 57.7 %)**, snipers 460 MB (1.29x, 20.7 %), mint 177 MB, creator 169 MB, insiders 83 MB, updated_at 26 MB, create_slot 21 MB, venue / anchored / sniper_window < 1.5 MB (bundlers/snipers are Array(String) of wallets, incompressible) |
| mint_daily (1.79 GB) | **last_sig 652 MB (1.06x, 36.4 %)**, **first_sig 652 MB (36.4 %)** [AggregateFunction(argMin/argMax, String, ...) states], mint 204 MB (1.44x), first_time 86 MB, vol_lamports 40 MB, fees_lamports 32 MB, min_slot / max_slot 32 / 32 MB, trades / sells / buys 19 / 18 / 18 MB, day 9 MB |
- Base58 identity strings (signature, trader, owner, to_owner/from_owner, first_sig/last_sig, bundlers) dominate every large table: trades 69.8 %, transfers 92.9 %, trader_pnl_daily 56.5 %, holder_state 77.4 %, mint_daily 72.7 %, cohorts 78 %.

```sql
SELECT now() AS ts, database, table, name, count() AS parts, sum(rows) AS rows, sum(bytes_on_disk) AS bytes, sum(data_compressed_bytes) AS compressed, sum(data_uncompressed_bytes) AS uncompressed, sum(marks) AS marks FROM system.projection_parts WHERE active GROUP BY database, table, name
```
- `creates.p_by_creator`: 13 active projection parts, **5,930,800 rows** (vs 4,185,896 base rows = 1.42x: projection parts of an RMT are not deduplicated until the base part merges), **259.7 MB on disk** (259.6 MB compressed / 580 MB uncompressed), 746 marks. Skip indexes: see 2.4 (trades idx_trader 470 MB + idx_mint 56.5 MB = 526.8 MB = 0.17 % of trades).

### 3.11 Marks (ts 2026-09-30 14:24:10)
```sql
SELECT now() AS ts, table, disk_name, count() AS parts, sum(marks) AS marks_sum, sum(rows) AS rows_sum, round(sum(rows)/sum(marks),1) AS rows_per_mark, sum(marks_bytes) AS marks_bytes, sum(primary_key_bytes_in_memory) AS pk_bytes, countIf(marks > 0 AND rows/marks < 4096) AS parts_small_granules FROM system.parts WHERE database='pulse' AND table IN ('trades','transfers','candles_1s','holder_state') AND active GROUP BY table, disk_name ORDER BY table, disk_name
```
| table | disk | parts | marks | rows | rows/mark | marks_bytes (.mrk on disk) | PK bytes in memory | parts with < 4,096 rows/mark |
|---|---|---|---|---|---|---|---|---|
| trades | default | 306 | 112,741 | 889.0 M | 7,886 | 15.3 MB | 11.5 MB | 56 |
| trades | blob | 1,365 | 112,729 | 870.0 M | 7,717 | 12.4 MB | 1.1 MB | **1,000** |
| transfers | blob | 1,940 | 48,483 | 372.1 M | 7,674 | 1.5 MB | 3.4 MB | 1,103 |
| transfers | default | 96 | 2,151 | 16.3 M | 7,577 | 0.1 MB | 0.3 MB | 46 |
| candles_1s | default | 171 | 23,877 | 193.3 M | 8,097 | 0.8 MB | 1.3 MB | 37 |
| holder_state | default | 17 | 19,808 | 162.1 M | 8,182 | 0.4 MB | 2.1 MB | 2 |
- trades: **225,470 marks total** (~7,800 rows/mark, i.e. adaptive granularity is effectively 8192 rows; the < 4,096 rows/mark parts are the 1,000 tiny blob parts with one final partial granule). Total `.mrk` bytes of the whole trades table = **27.7 MB**; the entire pulse mark set is well under 100 MB.
- Yet `MarkCacheBytes` = 2,147,483,480 (100 % of 2 GiB) with **7,066,250 cached files** (1.3): ~304 B per cached entry. With ~7,225 active parts × ≤ 45 columns ≈ 325 k live mark files, > 95 % of the mark-cache entries belong to parts that no longer exist (the ~1 M NewPart + ~1 M RemovePart per day churn; the SLRU only evicts under pressure and the key is the file path, so entries for dropped parts stay until pushed out). The mark cache is "full" of dead tiny-part marks, not of the hot table's marks: MarkCacheMisses are only 0.23 % (1.7) so the useful working set fits with room to spare.

---

## PART 4 — Data shape (bounded row-level queries on hot partitions; metadata elsewhere) (measured 2026-09-30 14:21-14:33 UTC)

### 4.1 trades rows per day (last 15 partitions, metadata, ts 14:21:11) and per month
```sql
SELECT now() AS ts, partition_id, disk_name, count() AS parts, sum(rows) AS rows_sum, sum(bytes_on_disk) AS bytes_sum, round(sum(bytes_on_disk)/sum(rows),1) AS bytes_per_row, min(min_time) AS min_t, max(max_time) AS max_t, max(modification_time) AS last_mod FROM system.parts WHERE database='pulse' AND table='trades' AND active AND partition_id >= '20260916' GROUP BY partition_id, disk_name ORDER BY partition_id
```
| partition | parts | rows | bytes | B/row | last part modification |
|---|---|---|---|---|---|
| 20260916 | 5 | 17,533,392 | 3.06 GB | 174.8 | 09-26 14:02 |
| 20260917 | 3 | 18,420,892 | 3.37 GB | 182.9 | 09-28 00:10 |
| 20260918 | 7 | 16,798,417 | 3.07 GB | 182.8 | 09-23 22:34 |
| 20260919 | 7 | 16,947,374 | 3.15 GB | 186.0 | 09-29 09:56 |
| 20260920 | 12 | 19,112,672 | 3.55 GB | 185.9 | 09-24 07:52 |
| 20260921 | 6 | 18,569,152 | 3.49 GB | 188.1 | 09-26 14:03 |
| 20260922 | 6 | 18,265,479 | 3.43 GB | 187.7 | 09-29 18:48 |
| 20260923 | 7 | 18,914,730 | 3.54 GB | 187.3 | 09-27 16:41 |
| 20260924 | 8 | 17,276,489 | 3.26 GB | 188.9 | 09-29 21:09 |
| 20260925 | 9 | 15,178,982 | 2.91 GB | 191.5 | 09-26 11:47 |
| 20260926 | 10 | 17,836,393 | 3.45 GB | 193.7 | 09-27 15:52 |
| 20260927 | 11 | 17,885,572 | 3.47 GB | 194.1 | 09-28 06:29 |
| 20260928 | 11 | 20,165,167 | 3.96 GB | 196.3 | 09-29 00:25 |
| 20260929 | 15 | 18,209,161 | 3.69 GB | 202.8 | 09-30 05:27 |
| 20260930 (to 14:21) | 13 | 10,874,969 | 2.32 GB | 213.7 | live |
- Steady ~15-20 M trades/day, **~3.0-4.0 GB/day on disk**; bytes/row rises from 175 (old, fully merged, pre-09-25 columns) to 214 (today, young parts + the columns added 09-25/26/29, see 4.3). Whole table: 304.24 GB / 1,758.7 M rows = **173 B/row** (blob 170.9 B/row, hot 175.0 B/row).
- Per month (from 3.1): 2026-06 76.3 M, 2026-07 496.1 M, 2026-08 649.3 M (297.5 M blob + 351.9 M hot), 2026-09 537.1 M (30 days); everything before 2026-06: 141 k rows total.

### 4.2 Day 20260929 basics (ts 14:24:57)
```sql
SELECT now() AS ts, count() AS rows, uniqExact(mint) AS mints, uniqExact(trader) AS traders, uniqExact(signature) AS sigs, uniqExact(signature, event_index) AS sig_ev, round(count()/uniqExact(signature),3) AS rows_per_sig, min(slot) AS min_slot, max(slot) AS max_slot, uniqExact(slot) AS slots FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 SETTINGS max_execution_time = 120
```
- rows **18,209,161** (= system.parts, no inactive/duplicate drift); distinct mints **86,884**; distinct traders **719,632**; distinct signatures **17,308,755**; distinct (signature, event_index) **18,209,082** (79 fewer than rows); **1.052 rows per signature** (multi-event txs); slots 451,473,824 → 451,796,515 (span 322,692), **322,417 distinct slots with trades = 99.9 % of the span**.

```sql
SELECT now() AS ts, count() AS mints, sum(c) AS rows, quantilesExact(0.5, 0.9, 0.99)(c) AS q50_90_99, max(c) AS max_c, countIf(c < 10) AS mints_lt10, round(100*countIf(c < 10)/count(),2) AS pct_mints_lt10, sumIf(c, c < 10) AS rows_lt10, round(100*sumIf(c, c < 10)/sum(c),2) AS pct_rows_lt10, sumIf(c, rn <= ceil(n*0.001)) AS rows_top_0_1pct, round(100*sumIf(c, rn <= ceil(n*0.001))/sum(c),2) AS pct_rows_top_0_1pct, sumIf(c, rn <= ceil(n*0.01)) AS rows_top_1pct, round(100*sumIf(c, rn <= ceil(n*0.01))/sum(c),2) AS pct_rows_top_1pct, countIf(c = 1) AS mints_eq1 FROM (SELECT c, row_number() OVER (ORDER BY c DESC) AS rn, count() OVER () AS n FROM (SELECT mint, count() AS c FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 GROUP BY mint)) SETTINGS max_execution_time = 120
```
- trades per mint: **p50 = 7, p90 = 245, p99 = 3,363, max = 217,599**. Mints with < 10 trades: **47,796 = 55.0 % of mints, holding 0.71 % of rows** (20,718 mints have exactly 1 trade). Top 0.1 % of mints (87 mints) = **18.7 % of rows**; top 1 % (869 mints) = **45.8 % of rows**.

```sql
SELECT now() AS ts, 'venue' AS dim, venue AS v, count() AS n, round(100*count()/18209161,2) AS pct FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 GROUP BY venue ORDER BY n DESC LIMIT 10 SETTINGS max_execution_time = 60
```
| venue | rows | % |
|---|---|---|
| pump.fun | 12,255,956 | 67.31 |
| meteora_damm_v2 | 2,974,655 | 16.34 |
| meteora_dbc | 958,419 | 5.26 |
| stonkfun | 495,322 | 2.72 |
| raydium_clmm | 429,533 | 2.36 |
| whirlpool | 416,605 | 2.29 |
| meteora_dlmm | 333,490 | 1.83 |
| raydium_cpmm | 249,484 | 1.37 |
| raydium_launchpad | 36,224 | 0.20 |
| bags | 32,733 | 0.18 |
(then bonk 8,422, raydium 7,012, …)

```sql
SELECT now() AS ts, ix_name, side, count() AS n, round(100*count()/18209161,2) AS pct FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 GROUP BY ix_name, side ORDER BY n DESC LIMIT 25 SETTINGS max_execution_time = 60
```
| ix_name (side) | rows | % |
|---|---|---|
| pumpswap_buy (buy) | 5,177,941 | 28.44 |
| pumpswap_sell (sell) | 3,325,351 | 18.26 |
| buy (buy) [pump.fun curve] | 1,992,007 | 10.94 |
| sell (sell) | 1,760,657 | 9.67 |
| damm_v2_sell / damm_v2_buy | 1,519,976 / 1,454,679 | 8.35 / 7.99 |
| dbc_sell / dbc_buy | 501,810 / 499,003 | 2.76 / 2.74 |
| buy_exact_in / sell_exact_in (stonkfun) | 284,071 / 256,397 | 1.56 / 1.41 |
| clmm_sell / clmm_buy | 214,818 / 214,715 | 1.18 / 1.18 |
| orca_sell / orca_buy | 210,470 / 206,135 | 1.16 / 1.13 |
| dlmm_buy / dlmm_sell | 170,858 / 162,632 | 0.94 / 0.89 |
| cpmm_buy / cpmm_sell | 135,880 / 113,604 | 0.75 / 0.62 |
| raydium_buy/sell, damm_v1_buy/sell, moonit_*, send_sell | 3,635 / 3,388 / 541 / 536 / 12-16 / 9 | < 0.02 |
- side split: **buy 9,851,749 (54.1 %) / sell 8,357,412 (45.9 %)** (sums of the rows above; `side` is always one of the two). ix_name and side are 1:1, so `side` is a redundant column.

```sql
SELECT now() AS ts, quote_mint, count() AS n, round(100*count()/18209161,2) AS pct FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 GROUP BY quote_mint ORDER BY n DESC LIMIT 10 SETTINGS max_execution_time = 60
```
- quote_mint = '' on **17,238,726 rows (94.67 %)**; the SOL mint `So111…112` does **not** appear as a value at all (empty means SOL-quoted). Non-empty, non-SOL quote_mint: **970,435 rows (5.33 %)** across the exotic-quote venues: top values `Xsc9qv…qEh` 127,709 (0.70 %), `DJTu7v…voF` 85,558, `DEW9dS…WDP` 77,545, `oPAiAi…jTZ` 68,968, `Xs3oZw…pH8` 68,875, `pumpCm…Dfn` 54,405, `NFLX7q…JLJ` 49,637, `CWZ6Bs…cMt` 25,025, `A7bdiY…XaS` 24,451.

```sql
SELECT now() AS ts, count() AS rows, countIf(quote_mint NOT IN ('', 'So11111111111111111111111111111111111111112')) AS non_sol_quote, countIf(quote_mint = '') AS quote_empty, countIf(pool = '') AS pool_empty, countIf(post_price_sol = 0) AS post_price_zero, countIf(pre_price_sol = 0) AS pre_price_zero, countIf(sol_amount_lamports = 0) AS sol_zero, countIf(token_amount_raw = 0) AS token_zero, countIf(is_mayhem = 1) AS mayhem, countIf(tx_index = 4294967295) AS tx_index_default, countIf(token_decimals_known = 0) AS decimals_unknown, countIf(trader = '') AS trader_empty, countIf(creator = '') AS creator_empty, countIf(writer_epoch = 0) AS writer_epoch_zero, groupUniqArray(writer_epoch) AS writer_epochs, countIf(fee_lamports = 0) AS fee_zero FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 SETTINGS max_execution_time = 120
```
| flag | rows | share |
|---|---|---|
| pool = '' | 5,294,026 | 29.07 % |
| post_price_sol = 0 | **13,693,640** | **75.20 %** |
| pre_price_sol = 0 | 13,387,753 | 73.52 % |
| tx_index = 4294967295 (default) | **12,507,967** | **68.69 %** |
| sol_amount_lamports = 0 | 0 | 0 |
| token_amount_raw = 0 | 2 | 0 |
| is_mayhem = 1 | 1,068,713 | 5.87 % |
| token_decimals_known = 0 | 554,273 | 3.04 % |
| trader = '' | 0 | 0 |
| creator = '' | 14,456,487 | 79.39 % (creator only filled for pump.fun curve trades) |
| fee_lamports = 0 | 1,019,857 | 5.60 % |
| writer_epoch = 0 | 0 | — ; distinct writer_epoch values on the day: **{1048608, 1048609, 1048610, 1048611, 1048612}** (5 writer generations in 24 h) |

```sql
SELECT now() AS ts, token_decimals_known, token_decimals_source, ohlc_main, ohlc_side_pool, count() AS n, round(100*count()/18209161,2) AS pct FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 GROUP BY token_decimals_known, token_decimals_source, ohlc_main, ohlc_side_pool ORDER BY n DESC LIMIT 20 SETTINGS max_execution_time = 60
```
| decimals_known | decimals_source | ohlc_main | ohlc_side_pool | rows | % |
|---|---|---|---|---|---|
| 1 | mint_account | 2 (default) | 0 | 9,667,889 | 53.09 |
| 1 | mint_account | 1 | 0 | 4,085,782 | 22.44 |
| 1 | program_invariant | 2 | 0 | 2,567,437 | 14.10 |
| 1 | program_invariant | 1 | 0 | 1,182,543 | 6.49 |
| 0 | venue_model | 2 | 0 | 285,941 | 1.57 |
| 0 | venue_model | 1 | 0 | 254,536 | 1.40 |
| 1 | mint_account | 0 | 0 | 77,130 | 0.42 |
| 1 | mint_account | 0 | 1 | 74,078 | 0.41 |
| 0 | unknown | 2 | 0 | 13,788 | 0.08 |
| 1 | program_invariant | 0 | 0 | 29 | 0 |
| 0 | unknown | 1 | 0 | 8 | 0 |
- token_decimals_source: mint_account 76.4 %, program_invariant 20.6 %, venue_model 2.97 %, unknown 0.08 %. ohlc_main: **2 (DEFAULT, "not evaluated") 68.8 %**, 1 = 30.3 %, 0 = 0.84 %; ohlc_side_pool = 1 on 74,078 rows (0.41 %).

**Why 69-75 % of a hot day carries default price/tx_index/ohlc values** (ts 14:26:14):
```sql
SELECT now() AS ts, writer_epoch, count() AS n, round(100*countIf(post_price_sol = 0)/count(),1) AS pct_post_price_zero, round(100*countIf(tx_index = 4294967295)/count(),1) AS pct_tx_index_default, round(100*countIf(pool = '')/count(),1) AS pct_pool_empty, min(ingest_time) AS min_ingest, max(ingest_time) AS max_ingest, uniqExact(_part) AS parts FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 GROUP BY writer_epoch ORDER BY n DESC SETTINGS max_execution_time = 120
```
| writer_epoch | rows | post_price_sol = 0 | tx_index default | pool = '' | ingest window |
|---|---|---|---|---|---|
| 1048608 | 12,507,967 | **100 %** | **100 %** | 28.7 % | 00:00:00 → 18:00:05 |
| 1048609 | 2,585,265 | 22.3 % | 0 % | 32.3 % | 18:00:34 → 20:44:24 |
| 1048610 | 1,938,545 | 21.0 % | 0 % | 30.1 % | 20:44:31 → 22:42:42 |
| 1048611 | 556,436 | 16.5 % | 0 % | 24.5 % | 22:42:48 → 23:15:25 |
| 1048612 | 620,948 | 17.8 % | 0 % | 24.4 % | 23:15:30 → 09-30 05:27:59 |
```sql
SELECT now() AS ts, substring(replaceRegexpAll(query, '\\s+', ' '), 1, 200) AS q, count() AS n, min(event_time) AS first_t, max(event_time) AS last_t FROM system.query_log WHERE event_time >= now() - INTERVAL 7 DAY AND type = 'QueryFinish' AND query_kind = 'Alter' AND has(tables, 'pulse.trades') AND query NOT ILIKE '%UPDATE %' AND query NOT ILIKE '%DELETE %' GROUP BY q ORDER BY first_t LIMIT 60
```
- `ALTER TABLE pulse.trades ADD COLUMN IF NOT EXISTS pre_price_sol …, post_price_sol …, ohlc_side_pool …`, `… ADD COLUMN tx_index UInt32 DEFAULT 4294967295`, `… ADD COLUMN ohlc_main UInt8 DEFAULT 2` were each executed **once, at 2026-09-29 18:00:27** (the writer_epoch 1048609 boot). The quote_* columns were added **2026-09-26 10:38:55** (6 boot re-runs since). The 15 other ADD COLUMN / ADD INDEX / MODIFY SETTING statements are idempotent boot migrations, re-run on **every indexer start: 10 boots in 7 days** (09-25 13:12:35, 13:12:38, 13:54:11, … 09-29 18:00:27); the 4 boots between 18:00 and 23:15 on 09-29 are the epochs above.
- So the 100 % defaults are **not a writer bug: the rows were written before the columns existed** and read back as DEFAULT. Physically (3.10) those 4 columns exist in 21.3 M rows only; the rest of the 1.76 B rows return the default on every read, and cold parts never get materialized (`prefer_not_to_merge`). After the 09-29 18:00 deploy, `post_price_sol` is still 0 on 16-22 % of rows and `pool = ''` on 24-32 % (venue-dependent, see below); `tx_index` is filled 100 %.

```sql
SELECT now() AS ts, venue, count() AS n, round(100*countIf(post_price_sol = 0)/count(),1) AS pct_post_price_zero, round(100*countIf(pre_price_sol = 0)/count(),1) AS pct_pre_price_zero, round(100*countIf(tx_index = 4294967295)/count(),1) AS pct_tx_index_default, round(100*countIf(pool = '')/count(),1) AS pct_pool_empty, round(100*countIf(creator = '')/count(),1) AS pct_creator_empty, round(100*countIf(fee_lamports = 0)/count(),1) AS pct_fee_zero, round(100*countIf(quote_mint = '')/count(),1) AS pct_quote_empty FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 GROUP BY venue ORDER BY n DESC LIMIT 12 SETTINGS max_execution_time = 120
```
| venue | rows | post_price 0 | pre_price 0 | tx_index default | pool '' | creator '' | fee 0 | quote '' |
|---|---|---|---|---|---|---|---|---|
| pump.fun | 12,255,956 | 77.3 | 74.6 | 67.7 | 30.6 | 69.4 | 8.0 | 98.2 |
| meteora_damm_v2 | 2,974,655 | 79.1 | 79.1 | 79.1 | 0 | 100 | 0 | 98.9 |
| meteora_dbc | 958,419 | 72.9 | 73.0 | 72.9 | 100 | 100 | 0 | 97.5 |
| stonkfun | 495,322 | 51.9 | 51.9 | 51.9 | 100 | 100 | 0 | 3.0 |
| raydium_clmm | 429,533 | 63.2 | 71.1 | 63.2 | 0 | 100 | 8.8 | 98.7 |
| whirlpool | 416,605 | 80.7 | 80.7 | 80.7 | 0 | 100 | 0 | 97.0 |
| meteora_dlmm | 333,490 | 60.7 | 60.7 | 60.6 | 0 | 100 | 0 | 99.9 |
| raydium_cpmm | 249,484 | 9.8 | 9.8 | 9.8 | 0 | 100 | 0 | 26.0 |
| raydium_launchpad | 36,224 | 66.4 | 66.4 | 66.4 | 100 | 100 | 0 | 88.9 |
| bags | 32,733 | 89.8 | 91.0 | 89.8 | 100 | 100 | 0 | 100 |
| bonk | 8,422 | 56.6 | 56.6 | 56.6 | 100 | 100 | 0 | 2.9 |
| raydium | 7,012 | 84.1 | 84.1 | 84.1 | 0 | 100 | 0 | 100 |
- For every non-pump.fun venue `post_price_zero == tx_index_default` to 0.1 %, i.e. after the 18:00 deploy price is populated 100 % for them; pump.fun is the only venue where post_price_sol stays 0 on ~9.6 % of post-deploy rows (77.3 - 67.7). `pool` is structurally empty for the bonding-curve venues (meteora_dbc, stonkfun, raydium_launchpad, bags, bonk) and on 30.6 % of pump.fun rows (curve trades vs pumpswap).

### 4.3 Duplicates on 20260929 and 20260928 (ts 14:27:31 / 14:27:32 / 14:29:11 / 14:29:32)
```sql
SELECT now() AS ts, count() AS rows, uniqExact(mint, slot, signature, event_index) AS uniq_full_key, count() - uniqExact(mint, slot, signature, event_index) AS surplus_full_key FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 SETTINGS max_execution_time = 120
```
```sql
SELECT now() AS ts, count() AS rows, uniqExact(signature, event_index) AS uniq_sig_ev, count() - uniqExact(signature, event_index) AS surplus_sig_ev FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260928 SETTINGS max_execution_time = 120
```
| day | rows | uniq (signature, event_index) | surplus | uniq (mint, slot, signature, event_index) | surplus |
|---|---|---|---|---|---|
| 20260929 | 18,209,161 | 18,209,082 | **79 (0.00043 %)** | **18,209,161** | **0** |
| 20260928 | 20,165,167 | 20,165,036 | **131 (0.00065 %)** | not measured (the 2-day combined uniqExact hit the proxy timeout) | — |
- **Exact-key (ORDER BY key + mint) duplicate groups on 20260929: 0.** There is no unmerged residue on a day-old partition. The only "duplicates" are (signature, event_index) pairs appearing with **two different slots**:
```sql
SELECT now() AS ts, h, count() AS c FROM (SELECT cityHash64(signature, event_index) AS h FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929) GROUP BY h HAVING c > 1 ORDER BY h LIMIT 10 SETTINGS max_execution_time = 120
```
```sql
SELECT now() AS ts, signature, event_index, mint, slot, venue, ix_name, side, trader, sol_amount_lamports, token_amount_raw, post_price_sol, toString(block_time) AS bt, toString(ingest_time) AS it, _part, writer_epoch FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 AND cityHash64(signature, event_index) IN (790359064914407471, 852394005919887714, 1081248208698061121, 1225721540880652901, 1556443631145638512) ORDER BY signature, event_index, ingest_time SETTINGS max_execution_time = 120
```
| signature (prefix) | ev | mint | slot A → slot B (Δ slots) | venue / ix | sol_amount A → B | token_amount | ingest A → B | parts |
|---|---|---|---|---|---|---|---|---|
| 2YF9U2Q1…PEL6 | 0 | F9uQx3…pump | 451776025 → 451776054 (+29) | pump.fun / sell | 69,516,037 → 68,942,147 | same 1,889,629,782,409 | 22:28:27 → 22:44:00 (+15.6 min) | different (_15 vs _9), epochs 1048610 / 1048611 |
| 2jificrq…YyuF | 0 | DNgNHH…pump | 451499565 → 451499591 (+26) | pump.fun / pumpswap_sell | 16,221,281 → 9,944,254 | same | 01:55:01 → 03:38:41 (+1.7 h) | **same part** (_66), same epoch |
| 3ymdABVo…LqKi | 0 | 9VDcqx…q3gP | 451715680 → 451715686 (+6) | pump.fun / sell | 56,760,836 → 56,760,836 | same | 17:58:35 → 18:06:23 | same part (_71), epochs 1048608 / 1048609 (deploy boundary) |
| 5jhoGUzy…j1Ba | 0 | 4NDRfD…pump | 451715680 → 451715700 (+20) | pump.fun / pumpswap_sell | 79,198,732 → 88,285,786 | same | 17:58:35 → 18:06:23 | same part (_71), epochs 1048608 / 1048609 |
| 7GY6QCdk…td9Q | 12000 | 5RM8Eg…yJaS | 451564260 → 451564272 (+12) | meteora_damm_v2 / damm_v2_sell | 3,840,049 → 3,903,704 | same | 06:43:12 → 06:59:43 (+16.5 min) | different (_65 vs _66) |
- Shape: same signature, same mint, same trader, same token amount, **different slot (6-29 later), different block_time, usually different sol_amount, second copy ingested 8 min - 1.7 h later**. A Solana signature lands in exactly one slot, so one of each pair is a phantom: these are re-landed / fork-replayed transactions written under a second slot (cf. the "processed-fork phantom trades" finding tracked in `architect/redesign/FINDINGS.md`; the rate here is **79/day on 09-29 and 131/day on 09-28**, i.e. 0.0004-0.0007 % of rows). Because `slot` is the first ORDER BY column, ReplacingMergeTree can never collapse them (different primary key) — 2 of the 5 samples are already in the same merged part. Whether they sit in different parts is therefore irrelevant to dedup: 3/5 in different parts, 2/5 in the same part.
- `non_replicated_deduplication_window = 1000` (block-level) has fired 38 times since 08-26 (DuplicatedInsertedBlocks, 1.7) — it does not address this.

### 4.4 Ingest lag / out-of-order writes on 20260929 (ts 14:28:02)
```sql
SELECT now() AS ts, count() AS rows, quantiles(0.5, 0.9, 0.99, 0.999)(lag_s) AS q50_90_99_999, max(lag_s) AS max_lag_s, min(lag_s) AS min_lag_s, countIf(lag_s < 5) AS lt_5s, countIf(lag_s >= 5 AND lag_s < 30) AS s5_30, countIf(lag_s >= 30 AND lag_s < 300) AS s30_5m, countIf(lag_s >= 300 AND lag_s < 3600) AS m5_1h, countIf(lag_s >= 3600 AND lag_s < 86400) AS h1_1d, countIf(lag_s >= 86400) AS gt_1d, countIf(lag_s < 0) AS negative, countIf(toDate(ingest_time) > toDate(block_time) + 1) AS ingest_day_gt_block_day_plus1, countIf(toDate(ingest_time) > toDate(block_time)) AS ingest_next_day FROM (SELECT (toUnixTimestamp64Milli(ingest_time) - toUnixTimestamp64Milli(block_time))/1000 AS lag_s, ingest_time, block_time FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929) SETTINGS max_execution_time = 120
```
- ingest_time - block_time: **p50 3.08 s, p90 5.43 s, p99 6.37 s, p99.9 9.16 s**, min 0.24 s, **max 46,275 s (12.9 h)**, negative 0.
- Buckets: < 5 s **15,109,994 (82.98 %)**; 5-30 s 3,084,397 (16.94 %); 30 s-5 min 1,412; 5 min-1 h 2,103; **1 h-1 d 11,255 (0.062 %)**; > 1 d 0. Rows ingested on the next calendar day: 2,596; ingested > 1 day after block day: 0.

```sql
SELECT now() AS ts, toYYYYMMDD(block_time) AS block_day, toDate(ingest_time) AS ingest_day, count() AS rows FROM pulse.trades WHERE toYYYYMMDD(block_time) BETWEEN 20260925 AND 20260929 GROUP BY block_day, ingest_day ORDER BY block_day, ingest_day SETTINGS max_execution_time = 120
```
```sql
SELECT now() AS ts, toDate(block_time) AS block_day, toDate(ingest_time) AS ingest_day, count() AS rows FROM pulse.trades WHERE toYYYYMMDD(block_time) BETWEEN 20260901 AND 20260924 GROUP BY block_day, ingest_day ORDER BY block_day, ingest_day SETTINGS max_execution_time = 120
```
(both ran in 2.9 s / 7.2 s; the full 09-01..09-29 window was covered, 89 + 10 rows)
| block day | same-day rows | next-day rows | later late writes (ingest day: rows) |
|---|---|---|---|
| 09-01 | 19,021,019 | 399 | 09-26: **6,743** |
| 09-02 | 17,495,384 | 231 | 09-05: 2, 09-08: 5, 09-09: 8, 09-26: **15,165** |
| 09-03 | 17,849,907 | 139 | 09-05: 7, 09-26: 2,558 |
| 09-04 | 15,397,216 | 297 | — |
| 09-05 | 15,123,837 | 185 | 09-26: 490 |
| 09-06 | 14,761,914 | 198 | 09-26: 1,552 |
| 09-07 | 17,328,311 | 358 | — |
| 09-08 | 18,004,136 | 352 | 09-26: 2,635 |
| 09-09 | 20,083,333 | **526,410** | 09-26: **137,051** |
| 09-10 | 19,872,551 | **447,489** | 09-26: 4,897 |
| 09-11 | 20,966,762 | **408,147** | 09-15: 3, 09-16: 2, 09-26: 2,161 |
| 09-12 | 19,014,700 | **350,722** | 09-14..17: 86, 09-26: 11,210 |
| 09-13 | 19,299,986 | **447,693** | 09-15..17: 11, 09-26: 7,794 |
| 09-14 | 19,566,222 | 258 | 09-26: 4,793 |
| 09-15 | 18,627,851 | **328,089** | 09-17: 1, 09-26: 11,832 |
| 09-16 | 17,524,193 | 2,406 | 09-18: 2, 09-26: 6,791 |
| 09-17 | 18,058,829 | **351,932** | 09-26: 10,131 |
| 09-18 | 16,275,017 | **523,400** | — |
| 09-19 | 16,566,421 | **354,197** | 09-21: 8, 09-22: 8, 09-25: 16, 09-26: **26,724** |
| 09-20 | 18,671,395 | **441,277** | — |
| 09-21 | 18,387,059 | **163,000** | 09-26: 19,093 |
| 09-22 | 18,225,601 | 34,317 | 09-25: 7, 09-26: 5,546, 09-27: 3, 09-29: 5 |
| 09-23 | 18,477,794 | **436,936** | — |
| 09-24 | 16,793,955 | **482,530** | 09-26: 2, 09-29: 2 |
| 09-25 | 15,178,485 | 497 | — |
| 09-26 | 17,835,423 | 970 | — |
| 09-27 | 17,878,014 | 7,558 | — |
| 09-28 | 20,164,089 | 1,078 | — |
| 09-29 | 18,206,565 | 2,596 | — |
- Two distinct late-write patterns, both **stopped after the 09-25 13:12 deploy**: (1) on 12 of the 16 days 09-09..09-24, **330 k-526 k rows (1.7-3.2 % of the day) were written on the following calendar day** (a daily after-midnight re-fill of the previous partition: these survive merges so they are new keys, not re-inserts); since 09-25 the next-day spill is 0.5-7.6 k rows = the genuine midnight-crossing lag. (2) on **2026-09-26 a single backfill wrote late rows into 19 partitions 09-01..09-22 (total ≈ 277 k rows, 137 k of them into 09-09)** — that is the "history-walk into old partitions" mechanism creating extra small parts on old, otherwise-final days (09-26 is also the day the part cadence regression began, 3.8).

### 4.5 Slot coverage on 20260929: slot_expected and ingest_breaks (ts 14:30:18)
`pulse.slot_expected` columns: slot, writer_epoch, expected_txs, expected_rows, committed_rows, chain, flushed_at (DateTime DEFAULT now()). `pulse.ingest_breaks` columns: kind, slot_from, slot_to, expected, landed, detail, status (DEFAULT 'open'), detected_at, updated_at, chain.
```sql
SELECT now() AS ts, count() AS rows, uniqExact(slot) AS slots_flushed, uniqExactIf(slot, expected_rows > 0) AS slots_expecting_rows, uniqExactIf(slot, expected_rows > 0 AND slot NOT IN (SELECT DISTINCT slot FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929)) AS expecting_but_absent_in_trades_0929, sum(expected_rows) AS expected_rows_sum, sum(committed_rows) AS committed_rows_sum, sum(expected_txs) AS expected_txs_sum, min(slot) AS min_slot, max(slot) AS max_slot, uniqExact(writer_epoch) AS epochs FROM pulse.slot_expected WHERE toDate(flushed_at) = '2026-09-29' SETTINGS max_execution_time = 120
```
- slot_expected flushed on 09-29: **322,132 rows = 322,132 distinct slots** (451,473,752 → 451,796,425; 5 writer epochs), 322,109 of them expecting rows; **expected_rows 18,178,123 vs committed_rows 18,176,199 (Δ 1,924 = 0.011 %)**; expected_txs 53.9 M (3.0 trade rows per candidate tx). Slots expecting rows but with **no trades row in the 20260929 partition: 72** (0.02 %; some of those may sit in the neighbouring partitions since flushed_at ≠ block day). trades has 322,417 distinct slots that day vs 322,132 flushed = the ledger covers 99.9 %.

```sql
SELECT now() AS ts, kind, status, count() AS n, sum(expected) AS expected_sum, sum(landed) AS landed_sum, min(updated_at) AS min_upd, max(updated_at) AS max_upd, min(slot_from) AS min_slot, max(slot_to) AS max_slot, countIf(updated_at >= now() - INTERVAL 7 DAY) AS n_last_7d FROM pulse.ingest_breaks GROUP BY kind, status ORDER BY n DESC
```
| kind | status | rows | expected | landed | updated_at window | last 7 d |
|---|---|---|---|---|---|---|
| slot_missing_rows | **open** | **211,488** | 13,325,059 | 13,001,931 | 09-10 20:59 → 09-30 14:27 | 149,735 |
| gap_queue | resolved | 14,661 | 0 | 6,015,352 | 09-25 13:14 → 09-30 14:30 | 14,661 |
| slot_missing_rows | resolved | 3,789 | 288,396 | 377,333 | 09-27 20:05 → 09-30 14:27 | 3,789 |
| phantom_finalized | open | 3,763 | 273,077 | 213,282 | 09-10 05:04 → 09-30 05:14 | 1,189 |
| slot_missing_rows | written_off | 3,313 | 225,899 | 220,005 | 09-27 17:05 → 09-30 14:27 | 3,313 |
| recount_delta | open | 960 | 18,355,891 | 12,048,056 | 09-10 → 09-30 05:14 | 435 |
| gap_queue | open | 574 | 0 | 0 | 09-25 → 09-30 14:21 | 574 |
| gap_queue | written_off | 358 | 0 | 0 | 09-27 → 09-29 20:27 (slots 441.7 M-442.2 M = mid-June) | 358 |
| pg_pulse_parity | open | 40 | 1,284 | 557 | 09-09 → 09-29 | 9 |
| candle_fold_parity | open | 13 | 16,803 | 16,950 | 09-12 → 09-22 | 0 |
| restart_gap | resolved / open | 11 / 1 | 0 | 1,722 / 0 | 09-25 → 09-30 | 12 |
| deploy_discard / expected_lost / gap_queue_scan | open / open / resolved | 1 / 1 / 1 | 0 / 739 / 28,406 | 0 | 09-19 / 09-29 23:15 / 09-25 | |
- **211,488 open `slot_missing_rows` breaks** (149,735 opened in the last 7 days = 21 k/day) claiming 13.33 M expected vs 13.00 M landed rows (**323 k rows short, 2.4 %**) — open, never resolved: the "resolved" (3,789) and "written_off" (3,313) states only exist since 09-27, i.e. the resolver is 3 days old and has closed 3.3 % of the backlog. `recount_delta` open: 960 rows claiming 18.36 M expected vs 12.05 M landed (6.3 M short) — the biggest unexplained delta in the ledger. `phantom_finalized` open 3,763 (273 k expected / 213 k landed). No evidence in this ledger that the 09-29 day itself is short (4.5 first query: 0.011 % gap), so the open breaks are mostly stale or double-counted claims from earlier weeks; UNKNOWN which without the app's resolver logic.

### 4.6 holder_state (161.7 M rows; three bounded passes, ts 14:30:18 / 14:31:05 / 14:31:50)
```sql
SELECT now() AS ts, count() AS rows, uniqCombined64(mint, owner) AS approx_distinct_keys, uniqCombined64(mint) AS approx_mints, countIf(balance_raw = 0) AS zero_balance_rows_raw, min(ver) AS min_ver, max(ver) AS max_ver, uniqExact(source) AS sources, groupUniqArray(source) AS source_vals FROM pulse.holder_state SETTINGS max_execution_time = 120
```
```sql
SELECT now() AS ts, count() AS rows_final, countIf(balance_raw = 0) AS zero_balance_latest, round(100*countIf(balance_raw = 0)/count(),2) AS pct_zero_latest FROM pulse.holder_state FINAL SETTINGS max_execution_time = 120
```
```sql
SELECT now() AS ts, count() AS mints, quantiles(0.5, 0.9, 0.99, 0.999)(c) AS owners_q50_90_99_999, max(c) AS max_owners, countIf(c > 100000) AS mints_gt_100k, countIf(c > 10000) AS mints_gt_10k, sumIf(c, c > 100000) AS rows_in_gt_100k, sum(c) AS rows FROM (SELECT mint, count() AS c FROM pulse.holder_state GROUP BY mint) SETTINGS max_execution_time = 120
```
- raw rows **162,163,491** (29.6 s scan); approx distinct (mint, owner) 132.8 M; **exact FINAL row count 133,029,551** → **29,133,940 surplus rows = 17.97 % of raw rows (21.9 % on top of the merged state)**. approx distinct mints 1.009 M (exact GROUP BY: **1,011,191**). ver ranges 3,682,872 → 69,919,768,872 (mixed units: small = slot-like, large = ms-epoch-like; two `source` values: bootstrap, stream).
- zero-balance: **58,075,208 raw rows (35.8 % of raw)**; on the latest version per key (FINAL) **57,031,504 = 42.87 %** of the 133.0 M current holder rows carry balance 0 (no TTL, no delete: every wallet that ever held a token stays forever).
- owners per mint (raw, incl. duplicates): p50 8, p90 218, p99 2,196, p99.9 6,492, **max 6,932,815** (one mint); 67 mints > 100 k owner rows (20.4 M rows = 12.6 % of the table), 887 mints > 10 k.

### 4.7 transfers rows per day (last 61 partitions, metadata, ts 14:31:05)
```sql
SELECT now() AS ts, partition_id, disk_name, count() AS parts, sum(rows) AS rows_sum, sum(bytes_on_disk) AS bytes_sum, round(sum(bytes_on_disk)/greatest(sum(rows),1),1) AS bytes_per_row FROM system.parts WHERE database='pulse' AND table='transfers' AND active AND partition_id >= '20260801' GROUP BY partition_id, disk_name ORDER BY partition_id
```
| window | rows/day | parts/day | B/row |
|---|---|---|---|
| 08-01 .. 08-24 (blob) | **8.1 M - 17.3 M** (typ. 10-16 M) | 2-24 | 98-115 |
| 08-25 (blob) | 13.0 M | **321** | 106 |
| 08-26 / 08-27 / 08-28 (blob) | 0.43 M / 6.7 M / 4.4 M | 33 / **291** / 27 | |
| 08-29 / 08-30 (blob) / 08-31 (default) | 7,398 / 24,089 / 20,895 | 2 / 1 / 2 | |
| 09-01 .. 09-26 (default) | **3 - 774,627 rows/day, typically 5-100 k** (09-02 172 k, 09-09 775 k, 09-19 109 k, 09-25 118 k; 09-18 = 3 rows, 09-20 = 7 rows, 09-24 = 107 rows) | 1-5 | 46-781 |
| 09-27 / 09-28 / 09-29 / 09-30 (to 14:31) | 1.56 M / 4.28 M / 4.71 M / 3.97 M | 8 / 7 / 11 / 10 | 100 / 92 / 87 / 85 |
- **transfers ingestion effectively stopped from 2026-08-29 to 2026-09-26** (29 days at 0.0-0.8 M/day vs 10-17 M/day before) and resumed on 09-27 at ~4.5 M/day (still ~3x below August). Per month (3.1): 2026-06 19.1 M, 07 25.9 M, 08 326.8 M, 09 16.2 M. Any holder/flow feature reading transfers for September is reading a hole.

### 4.8 trades_unpriced, last 8 day-partitions (ts 14:31:05)
```sql
SELECT now() AS ts, reason, venue, count() AS n, uniqExact(mint) AS mints, min(toDate(block_time)) AS min_day, max(toDate(block_time)) AS max_day FROM pulse.trades_unpriced WHERE toYYYYMMDD(block_time) BETWEEN 20260923 AND 20260930 GROUP BY reason, venue ORDER BY n DESC LIMIT 30 SETTINGS max_execution_time = 60
```
| reason | venue | rows (8 d) | mints |
|---|---|---|---|
| dust | meteora_damm_v2 | **5,826,964** | 74,224 |
| dust | pump.fun | **4,344,046** | 146,959 |
| exotic_quote | stonkfun | 543,971 | 18,205 |
| exotic_quote | pumpswap | 206,599 | 851 |
| exotic_quote | pump.fun | 116,066 | 5,137 |
| dust | meteora_dbc | 113,398 | 22,865 |
| dust | stonkfun | 110,077 | 8,762 |
| exotic_quote | meteora_damm_v2 / raydium_cpmm / orca / meteora_dbc / raydium_clmm / raydium_launchpad / meteora_damm_v1 / bonk / meteora_dlmm / raydium_amm / jupiter_studio | 27,736 / 22,480 / 16,106 / 14,136 / 6,064 / 4,443 / 4,028 / 1,563 / 981 / 470 / 314 | |
| dust | bags / raydium_launchpad / jupiter_studio / bonk / moonshot / meteora_damm_v1 / raydium_cpmm / moonit / heaven / meteora_damm_v2_native | 10,182 / 5,527 / 2,173 / 694 / 505 / 348 / 162 / 56 / 44 / 29 | |
| implausible_quote | pumpswap / stonkfun | 149 / 132 | 1 / 83 |
- ≈ **11.4 M unpriced rows in 8 days (1.4 M/day = 7.7 % of the trades volume)**, 91 % of them `dust` (pool reserves < 0.1 SOL) on damm_v2 and pump.fun; `exotic_quote` 0.97 M (8.5 %). The venue labels here (`pumpswap`, `orca`, `raydium_amm`, `meteora_damm_v1`) differ from the `venue` values used in trades (`pump.fun`, `whirlpool`, `raydium`, …) — two venue vocabularies for the same programs.

### 4.9 candles_1m / candles_1s rows per day partition (metadata, ts 14:31:50) and candles_1s unmerged ratio
```sql
SELECT now() AS ts, table, partition_id, count() AS parts, sum(rows) AS rows_sum, sum(bytes_on_disk) AS bytes_sum FROM system.parts WHERE database='pulse' AND table IN ('candles_1s','candles_1m') AND active AND partition_id >= '20260822' GROUP BY table, partition_id ORDER BY table, partition_id
```
- candles_1m: 670 k-1.10 M rows/day, 52-86 MB/day, 2-8 parts/day; **hole 2026-08-27..08-30: 13,396 / 40,956 / 471 / 7,413 rows** (vs ~0.9-1.1 M on neighbouring days); 09-30 so far 589 k. (Partitions 20250930..20260821 not listed here; 366 partitions total.)
- candles_1s: 5.6-8.1 M rows/day, 400-580 MB/day, 1-12 parts/day; oldest partition 20260825 has **51 rows** (TTL 30 d drops whole partitions; 08-26..08-30 already gone), 20260831 4.38 M (partial).
```sql
SELECT now() AS t0, count() AS rows, uniqExact(mint, ts) AS uniq_keys, count() - uniqExact(mint, ts) AS surplus, round(100*(count() - uniqExact(mint, ts))/count(),2) AS pct_unmerged, uniqExact(mint) AS mints, sum(trades) AS trades_folded FROM pulse.candles_1s WHERE toYYYYMMDD(ts) = 20260929 SETTINGS max_execution_time = 120
```
- candles_1s 20260929: **6,630,569 rows, 6,630,244 distinct (mint, ts) → 325 unmerged (0.005 %)**; 86,883 mints (trades had 86,884); `sum(trades)` folded = **18,209,076 vs 18,209,161 trades rows** (85 rows excluded by the MV's `isFinite(price_sol) AND price_sol > 0`) — no double-fold on that day.

### 4.10 mint_daily (ts 14:32:10)
```sql
SELECT now() AS t0, count() AS rows, uniqExact(mint) AS mints, uniqExact(mint, day) AS uniq_keys, min(day) AS min_day, max(day) AS max_day, countIf(day = '2026-09-29') AS rows_0929, uniqExactIf(mint, day = '2026-09-29') AS mints_0929, sumIf(trades, day = '2026-09-29') AS trades_0929, countIf(day = '2026-09-28') AS rows_0928, uniqExactIf(mint, day = '2026-09-28') AS mints_0928, countIf(day < '2026-08-07') AS rows_before_0807 FROM pulse.mint_daily SETTINGS max_execution_time = 120
```
- **6,596,715 rows, 3,909,729 distinct mints, 6,244,512 distinct (mint, day)** → 352,203 unmerged rows (5.3 %); day range **2024-08-20 → 2026-09-30**; 2,317,634 rows (35 %) for days before 2026-08-07 (the MV's `WHERE block_time >= '2026-08-07'` cut-off: those rows come from the backfill path).
- 2026-09-29: 96,410 rows for **86,884 distinct mints (= trades' distinct mints exactly)**, `sum(trades)` = **18,209,161 = trades row count exactly** (no inflation, 9,526 rows still unmerged); 2026-09-28: 85,564 rows = 85,564 mints (fully merged).

### 4.11 creates / token_card / coverage / holder_book_meta (ts 14:32:34 / 14:32:49)
```sql
SELECT now() AS t0, count() AS rows, uniqExact(mint) AS uniq_keys, count() - uniqExact(mint) AS surplus, round(100*(count()-uniqExact(mint))/count(),2) AS pct_unmerged, min(block_time) AS min_bt, max(block_time) AS max_bt, quantiles(0.1, 0.5, 0.9)(toUnixTimestamp(block_time)) AS q_bt_unix, countIf(block_time >= now() - INTERVAL 30 DAY) AS rows_last_30d, countIf(block_time >= now() - INTERVAL 7 DAY) AS rows_last_7d, uniqExact(venue) AS venues FROM pulse.creates SETTINGS max_execution_time = 120
```
```sql
SELECT now() AS t0, count() AS rows, uniqExact(chain, mint) AS uniq_keys, count() - uniqExact(chain, mint) AS surplus, round(100*(count()-uniqExact(chain, mint))/count(),2) AS pct_unmerged, min(updated_at) AS min_upd, max(updated_at) AS max_upd, quantiles(0.1, 0.5, 0.9)(toUnixTimestamp(updated_at)) AS q_upd_unix, countIf(updated_at >= now() - INTERVAL 7 DAY) AS rows_last_7d, countIf(updated_at >= now() - INTERVAL 1 DAY) AS rows_last_1d, min(ver) AS min_ver, max(ver) AS max_ver, countIf(created_at = toDateTime64(0,3)) AS created_at_zero FROM pulse.token_card SETTINGS max_execution_time = 120
```
```sql
SELECT now() AS t0, count() AS rows, uniqExact(mint) AS uniq_keys, count() - uniqExact(mint) AS surplus, round(100*(count()-uniqExact(mint))/count(),2) AS pct_unmerged, min(updated_at) AS min_upd, max(updated_at) AS max_upd, quantiles(0.1, 0.5, 0.9)(toUnixTimestamp(updated_at)) AS q_upd_unix, countIf(updated_at >= now() - INTERVAL 7 DAY) AS rows_last_7d, countIf(reached_birth = 1) AS reached_birth FROM pulse.coverage SETTINGS max_execution_time = 120
```
```sql
SELECT now() AS t0, count() AS rows, uniqExact(mint) AS uniq_keys, count() - uniqExact(mint) AS surplus, round(100*(count()-uniqExact(mint))/count(),2) AS pct_unmerged, min(as_of) AS min_as_of, max(as_of) AS max_as_of, quantiles(0.1, 0.5, 0.9)(toUnixTimestamp(as_of)) AS q_asof_unix, countIf(as_of >= now() - INTERVAL 7 DAY) AS rows_last_7d, countIf(complete = 1) AS complete_rows, min(ver) AS min_ver, max(ver) AS max_ver FROM pulse.holder_book_meta SETTINGS max_execution_time = 120
```
| table | rows | distinct keys | unmerged surplus | version column | min → max | p10 / p50 / p90 of version time | rows updated last 7 d |
|---|---|---|---|---|---|---|---|
| creates | 4,187,046 | 3,977,620 | 209,426 (**5.0 %**) | block_time | 2025-09-01 → live | 2026-06-21 / **2026-08-12** / 2026-09-22 | 358,352 (30 d: 1,278,475; 23 venues) |
| token_card | 2,534,353 | 1,603,425 | **930,928 (36.7 %)** | updated_at (MATERIALIZED now()) | 2026-09-09 12:53 → live | 2026-09-13 / **2026-09-22** / 2026-09-28 | 1,166,831 (1 d: 147,634); ver 3 → 1.15e18 (mixed units); created_at = 0 on 0 rows |
| coverage | 2,475,375 | 2,319,497 | 155,878 (6.3 %) | updated_at | 2026-06-12 → live | 2026-06-26 / **2026-08-24** / 2026-09-24 | 268,274; reached_birth = 1 on 2,253,842 (91 %) |
| holder_book_meta | 2,112,203 | 2,058,413 | 53,790 (2.55 %) | as_of | 2026-08-17 → live | 2026-08-21 / **2026-09-09** / 2026-09-26 | 401,285; complete = 1 on only **10,237 (0.5 %)**; ver 992 → 6.99e10 |
- token_card is the worst-merged RMT on the server (36.7 % surplus with 12 active + 122 inactive parts; 17.8 k inserts/day of 12 rows each, 3.6): every `FINAL`/argMax read over it processes 1.58x the live rows. Its `updated_at` is MATERIALIZED now() so the p50 "2026-09-22" is the last rewrite, not content age. holder_book_meta `complete = 1` on 0.5 % of mints means 99.5 % of holder books are declared incomplete.

---

## EXPLAIN section — index behaviour on the live tables (ts 2026-09-30 14:32-14:34)

Specimens (ts 14:32:10 / 14:32:49):
```sql
SELECT mint, count() AS c, min(slot) AS min_slot, max(slot) AS max_slot FROM pulse.trades WHERE toYYYYMMDD(block_time) = 20260929 GROUP BY mint HAVING c BETWEEN 900 AND 1100 ORDER BY mint LIMIT 3 SETTINGS max_execution_time = 120
```
- `1NJMqVM4PadjuzYmeB7zV7q7DV8oB3ExaQCd9x6KsLz` 1,096 trades, slots 451,474,494 → 451,796,164 (used as M below); `1nw7hk7SoS1r5uCy9HbNx8JLJuwq6DEYK1KuXU3pump` 1,100; `1zJX5gRnjLgmTpq5sVwkq69mNDQkCemqoasyjaPW6jm` 927.
```sql
SELECT mint, uniqExact(toYYYYMMDD(block_time)) AS d, count() AS c, min(block_time) AS min_bt, max(block_time) AS max_bt FROM pulse.transfers WHERE toYYYYMMDD(block_time) >= 20260801 GROUP BY mint ORDER BY d DESC, c DESC LIMIT 3 SETTINGS max_execution_time = 120
```
- old mint: `Ai66LHZG9MCzg1WKdawwqduVAXpNDUuV8M3uyq5ppump` — transfers on all **54** partitions since 08-01, 2,378,278 rows (08-01 00:00 → live). (24 s query; 388 M rows scanned.)

Full `EXPLAIN indexes = 1` outputs (verbatim, one line per plan row):

**(1)** `EXPLAIN indexes = 1 SELECT count() FROM pulse.trades WHERE mint = '1NJMqVM4PadjuzYmeB7zV7q7DV8oB3ExaQCd9x6KsLz'`
```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      Filter ((WHERE + Change column names to column identifiers))
        ReadFromMergeTree (pulse.trades)
        Indexes:
          MinMax
            Condition: true
            Parts: 1666/1666
            Granules: 223811/223811
          Partition
            Condition: true
            Parts: 1666/1666
            Granules: 223811/223811
          PrimaryKey
            Condition: true
            Parts: 1666/1666
            Granules: 223811/223811
          Skip
            Name: idx_mint
            Description: bloom_filter GRANULARITY 4
            Parts: 270/1666
            Granules: 5261/223811
```
- No partition/PK pruning at all for a mint-only predicate; the bloom filter (built per 4 granules = 32 k rows) leaves **270 parts / 5,261 granules ≈ 43.1 M rows to read for 1,096 result rows (≈ 39,000 rows read per row out)**, spread over both disks.

**(2)** `... WHERE mint = 'M' AND slot >= 451474494`
```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      Expression
        ReadFromMergeTree (pulse.trades)
        Indexes:
          MinMax
            Condition: true
            Parts: 1665/1665
            Granules: 223812/223812
          Partition
            Condition: true
            Parts: 1665/1665
            Granules: 223812/223812
          PrimaryKey
            Keys: 
              slot
            Condition: (slot in [451474494, +Inf))
            Parts: 23/1665
            Granules: 3736/223812
          Skip
            Name: idx_mint
            Description: bloom_filter GRANULARITY 4
            Parts: 20/23
            Granules: 1352/223812
```
- A slot lower bound (= "since the mint's first trade of the day") prunes by PK to 23 parts / 3,736 granules; the bloom filter then leaves **20 parts / 1,352 granules ≈ 11.1 M rows for 1,096 rows out (≈ 10,000x)**. Note: a slot bound does NOT prune partitions (partition key is block_time), so the MinMax/Partition stages stay at 1665/1665.

**(3)** `EXPLAIN indexes = 1 SELECT count() FROM pulse.transfers WHERE mint = 'M'`
```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      Filter ((WHERE + Change column names to column identifiers))
        ReadFromMergeTree (pulse.transfers)
        Indexes:
          MinMax
            Condition: true
            Parts: 2034/2034
            Granules: 48599/48599
          Partition
            Condition: true
            Parts: 2034/2034
            Granules: 48599/48599
          PrimaryKey
            Keys: 
              mint
            Condition: (mint in ['1NJMqVM4PadjuzYmeB7zV7q7DV8oB3ExaQCd9x6KsLz', '1NJMqVM4PadjuzYmeB7zV7q7DV8oB3ExaQCd9x6KsLz'])
            Parts: 868/2034
            Granules: 868/48599
```
**(4)** `... transfers WHERE mint = 'M' AND block_time >= '2026-09-01'`
```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      Expression
        ReadFromMergeTree (pulse.transfers)
        Indexes:
          MinMax
            Keys: 
              block_time
            Condition: (block_time in ['1788220800', +Inf))
            Parts: 92/2034
            Granules: 2053/48599
          Partition
            Keys: 
              toYYYYMMDD(block_time)
            Condition: (toYYYYMMDD(block_time) in [20260901, +Inf))
            Parts: 92/92
            Granules: 2053/2053
          PrimaryKey
            Keys: 
              mint
            Condition: (mint in ['1NJMqVM4PadjuzYmeB7zV7q7DV8oB3ExaQCd9x6KsLz', '1NJMqVM4PadjuzYmeB7zV7q7DV8oB3ExaQCd9x6KsLz'])
            Parts: 53/92
            Granules: 53/2053
```
**(5)** `EXPLAIN indexes = 1 SELECT count() FROM pulse.trades WHERE slot BETWEEN 451474494 AND 451475494`
```
Expression ((Project names + Projection))
  AggregatingProjection
    Expression (Before GROUP BY)
      Filter ((WHERE + Change column names to column identifiers))
        ReadFromMergeTree (pulse.trades)
        Indexes:
          MinMax
            Condition: true
            Parts: 1667/1667
            Granules: 223814/223814
          Partition
            Condition: true
            Parts: 1667/1667
            Granules: 223814/223814
          PrimaryKey
            Keys: 
              slot
            Condition: and((slot in (-Inf, 451475494]), (slot in [451474494, +Inf)))
            Parts: 1/1667
            Granules: 8/223814
    ReadFromPreparedSource (Optimized trivial count)
```
- A 1,000-slot window on trades is the ideal case for the current key: **1 part / 8 granules** (~65 k rows) and the implicit `_minmax_count_projection` answers part of it without reading.

**(6)** `EXPLAIN indexes = 1 SELECT count() FROM pulse.transfers WHERE slot BETWEEN 451474494 AND 451475494`
```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      Filter ((WHERE + Change column names to column identifiers))
        ReadFromMergeTree (pulse.transfers)
        Indexes:
          MinMax
            Condition: true
            Parts: 2034/2034
            Granules: 48599/48599
          Partition
            Condition: true
            Parts: 2034/2034
            Granules: 48599/48599
          PrimaryKey
            Keys: 
              slot
            Condition: and((slot in (-Inf, 451475494]), (slot in [451474494, +Inf)))
            Parts: 1641/2034
            Granules: 15703/48599
```
- On the mint-first table a slot-only predicate is the worst case: **1,641 parts / 15,703 granules (32 % of the table, ~129 M rows)** for a 1,000-slot window, because `slot` is the second key column and every mint's block in every part may contain the window. Any "by slot range" reader (backfill, reconciler, gap-heal) against transfers pays this.

**(7)** `EXPLAIN indexes = 1 SELECT count() FROM pulse.transfers WHERE mint = 'Ai66LHZG9MCzg1WKdawwqduVAXpNDUuV8M3uyq5ppump'`
```
Expression ((Project names + Projection))
  AggregatingProjection
    Expression (Before GROUP BY)
      Filter ((WHERE + Change column names to column identifiers))
        ReadFromMergeTree (pulse.transfers)
        Indexes:
          MinMax
            Condition: true
            Parts: 2036/2036
            Granules: 48601/48601
          Partition
            Condition: true
            Parts: 2036/2036
            Granules: 48601/48601
          PrimaryKey
            Keys: 
              mint
            Condition: (mint in ['Ai66LHZG9MCzg1WKdawwqduVAXpNDUuV8M3uyq5ppump', 'Ai66LHZG9MCzg1WKdawwqduVAXpNDUuV8M3uyq5ppump'])
            Parts: 1571/2036
            Granules: 1849/48601
    ReadFromPreparedSource (Optimized trivial count)
```
- Mint-first read floor specimen: an active mint present in most day partitions must open **1,571 of 2,036 parts (77 %)** but only **1,849 granules (3.8 %)**: the PK brackets the mint to ~1.2 granules per part. The cost is dominated by the number of parts (one PK lookup + one mark range per part), not by rows.

### Actual runs of (3), (4), (7) with `SETTINGS max_execution_time = 60` and their `system.query_log` rows (ts 14:33:43-14:33:57)
```sql
SELECT count() AS c, 'q3_transfers_mint_only' AS tag FROM pulse.transfers WHERE mint = '1NJMqVM4PadjuzYmeB7zV7q7DV8oB3ExaQCd9x6KsLz' SETTINGS max_execution_time = 60
SELECT count() AS c, 'q4_transfers_mint_bt' AS tag FROM pulse.transfers WHERE mint = '1NJMqVM4PadjuzYmeB7zV7q7DV8oB3ExaQCd9x6KsLz' AND block_time >= '2026-09-01' SETTINGS max_execution_time = 60
SELECT count() AS c, 'q7_transfers_old_mint' AS tag FROM pulse.transfers WHERE mint = 'Ai66LHZG9MCzg1WKdawwqduVAXpNDUuV8M3uyq5ppump' SETTINGS max_execution_time = 60
```
```sql
SELECT event_time, query_duration_ms, read_rows, read_bytes, result_rows, memory_usage, ProfileEvents['SelectedParts'] AS selected_parts, ProfileEvents['SelectedMarks'] AS selected_marks, ProfileEvents['SelectedRanges'] AS selected_ranges, ProfileEvents['ReadBufferFromAzureBytes'] AS azure_bytes, ProfileEvents['CachedReadBufferReadFromCacheBytes'] AS cache_bytes, ProfileEvents['CachedReadBufferReadFromSourceBytes'] AS source_bytes, ProfileEvents['AzureGetObject'] AS azure_gets, ProfileEvents['MarkCacheMisses'] AS mark_misses, ProfileEvents['OSReadBytes'] AS os_read_bytes, extract(query, 'q[347]_[a-z_]+') AS tag FROM system.query_log WHERE type = 'QueryFinish' AND user = 'ops_mcp_ro' AND event_time >= now() - INTERVAL 15 MINUTE AND query LIKE '%FROM pulse.transfers WHERE mint = %' AND query LIKE '%tag%' ORDER BY event_time
```
| query | result | duration | read_rows | read_bytes | SelectedParts | SelectedMarks | SelectedRanges | from blob cache | from Azure | OS read | rows read per row out |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (3) transfers mint only | 6,485 | **460 ms** | **7,007,771** | 371.2 MB | **868** | 868 | 868 | 85.0 MB | 0 (0 GETs) | 30.1 MB | 1,081 |
| (4) transfers mint + block_time >= 09-01 | 6,485 | **20 ms** | 417,238 | 22.7 MB | 55 | 55 | 55 | 0 | 0 | 1.0 MB | 64 |
| (7) transfers old mint (2.39 M rows) | 2,385,505 | **553 ms** | 8,447,850 | 447.5 MB | **1,569** | 1,642 | 1,569 | 100.9 MB | 0 | 4.9 MB | 3.5 |
- (3) vs (4): the same 6,485 rows cost 17x more rows read and 23x more time without a time bound, because 815 of the 868 selected parts are old blob parts containing zero rows of the mint that the PK still cannot exclude (one granule per part must be opened). (7): for a mint with 2.4 M rows the mint-first key reads only 3.5 rows per row out, and **1,569 parts in 553 ms = 0.35 ms per part** with the file cache warm and **0 Azure GETs** — that is the empirical read floor of a mint-first table at this part count: cost scales with parts touched (~1 granule each), not with data volume. All three ran entirely from the local disk + the 45 GiB blob cache (source_bytes 0), so these are warm-cache numbers; a cold blob read would add ≥ 1 GET per part (1.72 M GETs/day are observed server-wide, 1.7).

---

## PART 5 — Verify / refute the prior audit's claims (MEASURED vs CLAIMED)

| # | claim | measured (this file) | verdict |
|---|---|---|---|
| (a) | trades 1.76 B rows / 283 GiB / ~49 % of bytes on blob | 1,758,708,020 rows / 283.36 GiB / blob 138.44 GiB = **48.9 % of bytes, 49.5 % of rows** (2.2) | **VERIFIED** |
| (b) | signature column share and ratio | signature = 153.33 GB = **50.55 %** of trades column bytes, ratio **1.02** (no codec, LZ4) (3.10); + trader 19.25 % @ 1.35 | **VERIFIED** |
| (c) | 1,365 blob parts / 451 partitions, 1,067 parts < 10 MiB | **1,365 / 451 / 1,067** (2.2, 3.3) | **VERIFIED exactly** |
| (d) | transfers 1,935 blob parts / 859 partitions | 1,936 (2.2) → 1,940 (3.3) / **859** | **VERIFIED** (±5 live) |
| (e) | ~470 k NewPart/day and ~200 GiB merged/day | 24 h window: **495 k NewPart, 254 GB = 237 GiB merged**; but by day: 294 k / 156 GB (09-24), 304 k / 160 GB (09-25), 458 k / 248 GB (09-26), **698-702 k / 417-426 GB (09-27/28)**, 665 k / 339 GB (09-29) (3.8). The figure depends entirely on which day was sampled; the 4x regression ran 09-26 → 09-29 22:00 and is fixed. | **VERIFIED for the regression window; the steady state is ~300 k / ~150 GiB** |
| (f) | txs_undecodable ~1,200 inactive parts and ~6 k mutations/day | **1,170 inactive parts** (2.3); **~6,700 mutations/day** (100 in 21.5 min, 3.9) and **142,041 MutatePart visits/day** (3.6) | **VERIFIED** |
| (g) | candles_1m 637 parts / 366 partitions | 628-631 / **366** (2.2, 3.5) | **VERIFIED** |
| (h) | holder_state 22 % unmerged duplicates, 36 % zero-balance | 162.16 M raw vs 133.03 M FINAL: surplus = **18.0 % of raw rows = 21.9 % on top of the merged state**; zero-balance **35.8 % of raw rows but 42.87 % of the latest state** (4.6) | **VERIFIED (22 %); zero-balance UNDERSTATED: 42.9 % on the current state** |
| (i) | 0.16 % residual duplicate keys/day | 20260929: exact-key surplus **0**, (signature, event_index) surplus **79 = 0.00043 %**; 20260928: 131 = 0.00065 % (4.3). Even counting phantom slot-pairs it is 250-400x lower than claimed. | **REFUTED** (unless the 0.16 % was measured on an unmerged, hours-old partition) |
| (j) | mark cache full 2 GiB ~7 M files | 2,147,483,480 B / **7,066,250 files** (1.3); but total `.mrk` bytes of all active pulse parts < 100 MB and trades' marks = 27.7 MB (3.11) → the cache is full of entries for **removed** parts (≈ 1 M NewPart + 1 M RemovePart per day) | **VERIFIED as a number; interpretation corrected: not the hot working set** |
| (k) | 848 broken-on-start detached parts | trades **848** (+ 296 in other tables = 1,144 total), all 2026-06-13..15, **0 bytes** (2.4) | **VERIFIED; they are empty directories** |
| (l) | 36 merge OOM aborts/day and memory cap 18.63 GiB | cap **18.63 GiB VERIFIED** (1.2); merge MEMORY_LIMIT_EXCEEDED in 7 d = **36 total, all at 2026-09-29 20:41:18** (one spike; 0 on 4 of 7 days) (3.9). system.errors 241 = 3,087 = query-level failures (87.5/day), not merges. | **REFUTED as a daily rate** |
| (m) | trades ~213 B/row on disk | whole table **173 B/row** (blob 170.9, hot 175.0); per partition 175-203 B/row for merged days; **213.7 B/row only for the live, unmerged 20260930 partition** (4.1) | **REFUTED for the table; VERIFIED only for today's partition** |
| (n) | 374 blob day partitions with < 1,000 rows | trades blob **345 partitions** (81,059 rows, 12.7 MB, 345 parts); transfers blob **739** (103,783 rows, 15.0 MB, 834 parts) (3.3) | **CLOSE for trades (345 vs 374); transfers is 2x worse** |
| (o) | watermark ~16 k inserts/day | **16,536 NewPart/day**, 74,934 in 6.6 d, for a 6-row table (3.6, 3.7) | **VERIFIED** |

---

## Summary of verified / refuted / new findings (Parts 3-5 + EXPLAIN)

1. trades: 1,758.7 M rows / 283.36 GiB, 48.9 % of bytes and 49.5 % of rows on blob; 173 B/row overall (not 213). Verified (a), (b), (c), (d), (g), (k), (o).
2. History-walk dust: trades has 384 blob partitions (2024-08 → 2026-05) holding 141 k rows / 22.4 MB but 23 % of its parts and 76 % of its partitions; 345 blob partitions have < 1,000 rows (prior: 374). transfers: 739 dust partitions / 834 parts for 104 k rows.
3. Blob part sizes: 1,067 of 1,365 trades blob parts are < 10 MiB (0.29 % of blob rows), median blob part = 48.7 KB; 23 parts > 1 GiB hold 40 % of blob rows. transfers blob: 1,784 of 1,940 parts < 10 MiB, median 102 KB.
4. Three partitions hold 27 % of all blob parts: transfers 20260825 (321 parts = MaxPartCountForPartition), transfers 20260827 (291), trades 20260731 (293); `prefer_not_to_merge = 1` on cold means they never compact.
5. 11 trades partitions (20260806..20260816) straddle both disks (the 60-day TTL move band); transfers 0.
6. Column bytes: signature 50.55 % + trader 19.25 % = 69.8 % of trades, ratios 1.02 / 1.35 (no codec). transfers: signature 65.6 %, owners 27.3 %. holder_state owner 77.4 %, trader_pnl_daily trader 56.5 %, mint_daily first_sig+last_sig 72.7 %, cohorts bundlers+snipers 78 %.
7. NEW: pre_price_sol, post_price_sol, ohlc_side_pool, tx_index, ohlc_main were ADDed on 2026-09-29 18:00:27 (quote_* on 09-26 10:38); they physically exist in 21.3 M rows (1.2 % of trades) and cold parts will never materialize them. On 20260929, 68.7 % of rows (writer_epoch 1048608, before 18:00) read 0 / default for all of them.
8. NEW: after the 09-29 deploy post_price_sol is still 0 on 16-22 % of rows (pump.fun 9.6 % of post-deploy rows), pool = '' on 24-32 %, tx_index filled 100 %; ohlc_main = 2 (default) on 68.8 % of the day.
9. NEW: part cadence regression measured hour by hour: trades NewPart 740/h (09-24/25) → ~3,150/h from 09-26 midday to 09-29 21:00 (170-320 rows per part) → ~850/h since 09-29 23:00 (780-1,080 rows/part). Total pulse NewPart 294 k → 702 k/day → back; merge write 156 GB → 426 GB/day → ~110 GB per half-day.
10. Every trades insert fans out to 5 MV inserts sequentially (parallel_view_processing = 0): 37.5 k NewPart/day each for candles_1s, mint_price_summary, trader_pnl_daily, mint_daily; 39 k for candles_1m. Writes per trades INSERT: 6 parts.
11. Write amplification (24 h): pulse merges rewrote ~254 GB for 17.9 GB inserted (14.2x); trades 30.7 GB for 4.6 GB (6.7x). Ten small single-partition RMTs (holder_book_meta, coverage, exec_fee_inflated, fee_claims, venue_reconciler_price_events, quote_price_log, creates, dex_checked, graduations, wallet_links) rewrite 190-730x their inserted bytes: ~72 GB/day of merge output for 0.25 GB of inserts. slot_expected rewrites 1.13 G rows/day (700x).
12. watermark (6 rows) receives 16,536 inserts/day; txs_undecodable (12.6 k rows) gets ~6,700 ALTER UPDATE mutations/day = 142 k part rewrites/day and 1,170 inactive parts.
13. candles_1m/candles_1s lightweight deletes (`UPDATE _row_exists = 0 WHERE mint IN (...)`) produced 562 k + 150 k MutatePart visits in 6.6 d (289 k-401 k/day on 09-27/28); `_row_exists` masks are physically present in both tables.
14. REFUTED (l): the "36 merge OOM aborts/day" are 36 aborts in one second (2026-09-29 20:41:18, total 20.3 GiB vs 18.63 GiB cap) affecting trades_unpriced/pools/quote_price_log/token_card; 0 on 4 of 7 days. Query-level MEMORY_LIMIT_EXCEEDED = 87.5/day.
15. 0 pending mutations, 0 merges running at both samples; only 100 finished mutations per table retained.
16. Marks: trades 225,470 marks (~7,800 rows/mark), 27.7 MB of .mrk files for the whole table; the 2 GiB / 7.07 M-file mark cache (claim j) is > 95 % entries of already-removed parts (300 B per entry), not the hot working set; miss rate 0.23 %.
17. creates.p_by_creator projection: 259.7 MB, 5.93 M rows for 4.19 M base rows (1.42x, RMT projection not deduplicated).
18. Day 20260929: 18,209,161 rows, 86,884 mints, 719,632 traders, 17.31 M signatures (1.052 rows/sig), 322,417 distinct slots = 99.9 % of the slot span.
19. Mint skew: p50 7 / p90 245 / p99 3,363 / max 217,599 trades per mint; 55 % of mints have < 10 trades (0.71 % of rows); top 0.1 % of mints = 18.7 % of rows, top 1 % = 45.8 %.
20. Venue: pump.fun 67.3 %, meteora_damm_v2 16.3 %, meteora_dbc 5.3 %, stonkfun 2.7 %, raydium_clmm 2.4 %, whirlpool 2.3 %; buy 54.1 % / sell 45.9 %; ix_name and side are 1:1 (side redundant). quote_mint = '' on 94.67 % (SOL is never written as a value), non-SOL quote 5.33 %.
21. token_decimals_source: mint_account 76.4 %, program_invariant 20.6 %, venue_model 3.0 %, unknown 0.08 %; is_mayhem 5.9 %; creator = '' 79.4 %; fee_lamports = 0 5.6 %; sol_amount = 0 never.
22. REFUTED (i): exact-key duplicate groups on 20260929 = 0; (signature, event_index) surplus = 79 rows (0.00043 %), 131 on 09-28 (0.00065 %). Every sampled pair is the same tx (same mint, trader, token amount) re-landed 6-29 slots later with a different sol_amount, ingested 8 min-1.7 h later: fork-replay phantoms that RMT can never collapse because slot leads the key.
23. Ingest lag on 09-29: p50 3.08 s, p90 5.43 s, p99 6.37 s, max 12.9 h; 83 % < 5 s; 11,255 rows (0.06 %) 1 h-1 d late; 0 > 1 day.
24. NEW: on 12 of the 16 days 09-09..09-24, 330 k-526 k rows (1.7-3.2 %) were written on the following day (a daily re-fill), and on 2026-09-26 one backfill wrote ~277 k late rows into 19 partitions 09-01..09-22 (137 k into 09-09). Both patterns stopped after the 09-25 13:12 deploy (since then 0.5-7.6 k next-day rows).
25. slot_expected for 09-29: 322,132 slots, expected 18,178,123 vs committed 18,176,199 rows (0.011 % short); 72 slots expecting rows have no trades row in the 09-29 partition.
26. ingest_breaks: 211,488 open `slot_missing_rows` (13.33 M expected vs 13.00 M landed, 323 k short) accumulating at ~21 k/day; resolver states exist only since 09-27 and have closed 3.3 %; `recount_delta` open claims 18.36 M expected vs 12.05 M landed; `phantom_finalized` open 3,763.
27. holder_state: 162.16 M raw rows vs 133.03 M merged keys (18.0 % of raw rows are surplus; claim h's 22 % holds relative to the merged state); zero-balance 35.8 % raw but 42.87 % of the current state (claim understated); 1,011,191 mints; owners/mint p50 8, p99 2,196, max 6.93 M; 67 mints > 100 k owners hold 12.6 % of rows.
28. NEW: transfers ingestion was effectively off from 2026-08-29 to 2026-09-26 (3-775 k rows/day vs 8-17 M/day in August; 09-18 = 3 rows) and resumed 09-27 at ~4.5 M/day. September holds 16.2 M rows vs 326.8 M in August.
29. trades_unpriced: 11.4 M rows in 8 days (1.4 M/day = 7.7 % of trades), 91 % `dust` on damm_v2 + pump.fun; its venue vocabulary (pumpswap, orca, raydium_amm) differs from trades' (pump.fun, whirlpool, raydium).
30. candles_1m has a hole 2026-08-27..08-30 (13 k / 41 k / 471 / 7 k rows vs ~1 M/day); candles_1s 20260929 is 99.995 % merged (325 surplus rows) and folds 18,209,076 of 18,209,161 trades (85 excluded by the price filter) — no double-fold.
31. mint_daily: 6.60 M rows, 3.91 M mints, 6.24 M keys (5.3 % unmerged); 09-29: 86,884 mints = trades exactly, sum(trades) = 18,209,161 = trades exactly; 35 % of rows predate the MV cut-off (backfill path).
32. token_card is 36.7 % unmerged (2.53 M rows / 1.60 M keys); creates 5.0 %, coverage 6.3 %, holder_book_meta 2.55 % (complete = 1 on only 0.5 % of mints). Median version age: creates 2026-08-12, coverage 2026-08-24, holder_book_meta 2026-09-09, token_card 2026-09-22 (updated_at is MATERIALIZED now()).
33. EXPLAIN (1) trades by mint only: no partition/PK pruning; bloom filter leaves 270 parts / 5,261 granules ≈ 43 M rows for 1,096 rows out (~39,000x). (2) adding `slot >=` prunes to 20 parts / 1,352 granules (~11 M rows, ~10,000x); slot bounds never prune partitions.
34. EXPLAIN (5)/(6): a 1,000-slot window costs 1 part / 8 granules on trades but 1,641 parts / 15,703 granules (32 % of the table) on mint-first transfers.
35. EXPLAIN (3)/(4) run: transfers by mint only = 868 parts, 7.0 M rows read, 371 MB, 460 ms for 6,485 rows (1,081 rows/row); with block_time >= 09-01 = 55 parts, 417 k rows, 22.7 MB, 20 ms (64 rows/row). 17x fewer rows for the same answer.
36. EXPLAIN (7) run (mint-first read floor): active mint with 2.39 M rows across 54 days opens 1,569 of 2,036 parts but only 1,642 marks; 8.45 M rows read, 553 ms, 0.35 ms/part, 0 Azure GETs (warm cache), 3.5 rows read per row out. Cost of a mint-first design scales with parts touched (~1 granule each), so its floor is set by parts-per-mint-lifetime, i.e. by merge health, not by data volume.
37. 10 indexer boots in 7 days re-ran 15 idempotent ALTERs each on pulse.trades; the 4 boots between 09-29 18:00 and 23:15 are the 4 writer epochs seen on the 09-29 partition.
38. ttl moves: 755 transfers MovePart events in 6.6 d, 37 in the last 24 h; 0 DownloadPart (no replicas); 0 parts on blob for any table but trades/transfers.
