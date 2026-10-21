# ClickHouse query, ingest and pipeline features for pulse.transfers

Date: 2026-10-21. Research only. Nothing was run against any cluster.

Production baseline: ClickHouse 24.8.14.39 LTS, single node, max_threads 1-4, 20 GB memory cap, mark_cache 2 GiB, uncompressed_cache 8 GiB, cold tier on Azure Blob.

## How versions were checked

- **[S]** means the default and version history were read from ClickHouse source this session. For 24.8 that is `Settings.h`, `MergeTreeSettings.h` and `ProfileEvents.cpp` at tag v24.8.14.39-lts. For today's defaults it is `Settings.cpp` and `MergeTreeSettings.cpp` on master, which carry an inline history of every default change.
  - 24.8 settings: https://github.com/ClickHouse/ClickHouse/blob/v24.8.14.39-lts/src/Core/Settings.h
  - 24.8 MergeTree settings: https://github.com/ClickHouse/ClickHouse/blob/v24.8.14.39-lts/src/Storages/MergeTree/MergeTreeSettings.h
  - master settings with history: https://github.com/ClickHouse/ClickHouse/blob/master/src/Core/Settings.cpp
  - master MergeTree settings: https://github.com/ClickHouse/ClickHouse/blob/master/src/Storages/MergeTree/MergeTreeSettings.cpp
  - profile events: https://github.com/ClickHouse/ClickHouse/blob/v24.8.14.39-lts/src/Common/ProfileEvents.cpp
- **[C]** means the official changelog was read this session.
  - 2024 releases (24.9 to 24.12): https://github.com/ClickHouse/ClickHouse/blob/v24.12.1.1614-stable/CHANGELOG.md and https://clickhouse.com/docs/whats-new/changelog/2024
  - 2025 releases: https://clickhouse.com/docs/whats-new/changelog/2025
  - 2026 releases: https://clickhouse.com/docs/whats-new/changelog
- **[D]** means the linked docs page was read this session.
- **[K]** means the linked docs page states the claim, but it was not re-read this session. These are long-standing features that predate 24.8. Re-check any [K] row before relying on it.
- Master contains defaults tagged 26.10 and 26.11. Those are not in any release yet, so they are marked "master only".

## Why the queries read 9.3 M rows

ORDER BY starts with `mint`, so `mint = X` already narrows each part to a few granules. The cost comes from the number of parts. Every one of the 2,985 parts that holds any row for mint X costs at least one granule (8,192 rows). Daily partitions also mean a mint lookup can never prune partitions.

No query setting removes that per-part floor on 24.8. The partition and part layout fix in issue 9 phase 1 is still the main lever.

The features below either:
- cut work inside the granules that are read (PREWHERE, skip indexes),
- skip repeated granules on later calls (query condition cache, 25.3+),
- remove the read altogether (precomputation, result cache), or
- reduce how many parts get created (ingest).

## Verdict summary

| Verdict | Feature | Where |
|---|---|---|
| USE | Keep PREWHERE on, and put `mint` and `kind` first explicitly | 24.8 |
| USE | Multi-column `bloom_filter` skip index on (from_owner, to_owner) for Q1 and Q2 | 24.8 (validate the OR with EXPLAIN) |
| USE | Query parameters, or external tables, for the long IN lists | 24.8 |
| USE | Small MV to a "mints with transfers" table for Q4 | 24.8 |
| USE | Per-owner leg table fed by an MV, deduplicated by key, for Q1 and Q2 | 24.8 |
| USE | Insert dedup: `non_replicated_deduplication_window` plus `insert_deduplication_token` | 24.8 |
| USE | Fewer, larger inserts (client batching, or `async_insert` with wait=1) | 24.8 |
| USE | Settings profiles, `max_execution_time` with `throw`, `priority`, `max_concurrent_queries_for_user` | 24.8 |
| USE | `system.query_log` ProfileEvents, `EXPLAIN indexes = 1`, `system.part_log` | 24.8 |
| USE (upgrade) | Query condition cache | 25.3 (on by default 25.4) |
| USE (upgrade) | Lightweight projections with `_part_offset` as owner indexes | 25.5 / 25.6 |
| USE (upgrade) | `use_skip_indexes_for_disjunctions` (separate indexes across an OR) | 25.12 |
| USE (upgrade) | CREATE WORKLOAD with CPU and query slots | SQL 24.11, CPU 25.4, query slots 25.6 |
| MAYBE | Query result cache for Q1 and Q2 with TTL around 15-20 s | 24.8 |
| MAYBE | Refreshable MV (APPEND) for per-day consistency counts | APPEND 24.9, production-ready 24.10 |
| MAYBE | Dictionaries (CLICKHOUSE source) for small hot lookups | 24.8 |
| MAYBE | `optimize_read_in_order` for Q3 | 24.8 |
| MAYBE | `prewarm_mark_cache`, primary key cache | 24.11 / 24.12 |
| MAYBE | Lazy materialization | 25.4 |
| NO | Parallel replicas, KeeperMap, insert quorum | single node |
| NO | Buffer engine, `timeout_overflow_mode = 'break'`, AggregatingMergeTree/SummingMergeTree MV fed by re-inserting writers | |

## 1. Query execution

| Feature | What it does | Version | In 24.8? | Verdict for this workload |
|---|---|---|---|---|
| PREWHERE / `optimize_move_to_prewhere` | Reads the filter columns first, then reads the other columns only for rows that pass. Default true. [S] | Old (long before 24.8) [S] | Yes, default on [S] | **USE.** It is already automatic. In Q1 it means `from_owner` and `to_owner` are read before `amount_raw`, `slot` and `block_time`. A hand-written `PREWHERE mint = X AND kind = 'transfer'` makes the order deterministic. |
| `move_all_conditions_to_prewhere` | Moves every viable condition into PREWHERE. [S] | Before 24.8 [S] | Yes, default true [S] | **USE (already on).** |
| Multi-stage PREWHERE (`enable_multiple_prewhere_read_steps`) | Splits AND conditions into steps, so each later column is read only for rows that survived the earlier steps. [S] | Before 24.8, default true [S] | Yes [S] | **USE (already on).** For Q2 and Q3, the `kind` LowCardinality column is cheap to evaluate before `from_owner`. |
| `allow_reorder_prewhere_conditions` | Lets the planner reorder PREWHERE conditions by estimated cost. [C] | 24.10 (on by default) [C][S] | No | MAYBE (upgrade). A small gain. |
| `optimize_move_to_prewhere_if_final` | Allows PREWHERE when the query uses FINAL. Default false in 24.8. [S] It becomes true in 26.10 on master only. [S] | Old; default change is master only | Yes, but off | **NO.** These queries use LIMIT BY, not FINAL. |
| Lazy materialization (`query_plan_optimize_lazy_materialization`) | Defers reading columns until after ORDER BY ... LIMIT has chosen the rows. Default on, limit 10 in 25.4, 100 in 25.11, 10000 in 25.12. [S][D] It needs the analyzer (25.8). [C] | 25.4 [S][D] https://clickhouse.com/docs/optimize/lazy-materialization | No | **MAYBE.** It only helps Top-N shapes. Q3 (`ORDER BY slot, event_index LIMIT 20000`) qualifies only on 25.12+, where the limit allows 20000. Q1, Q2 and Q4 do not benefit. |
| Query condition cache (`use_query_condition_cache`) | Stores 1 bit per (filter condition, granule): 0 means "no row matches, skip". The default cache is 100 MB. Entries are lost on restart. New parts have no entries, so they are always read. [D] https://clickhouse.com/docs/operations/query-condition-cache | Added 25.3, on by default 25.4 [S][C]. In 25.10 it runs before PK and skip-index analysis. [C] In 26.x, granules eliminated by non-last AND conjuncts are cached. [C] | No | **USE after upgrade.** This is the best fit for "same mint, same owner list every 20 s". After the first Q1 or Q2 call, granules of mint X with none of the 100 owners are skipped without being read. Q3 gains less, because its slot bounds change on every call and the constants are part of the key. Verify with QueryConditionCacheHits/Misses (master only). [S] Blog: https://clickhouse.com/blog/introducing-the-clickhouse-query-condition-cache |
| Query result cache (`use_query_cache`) | Caches the full result. It is NOT invalidated by inserts and expires by TTL (default 60 s). It throws on non-deterministic functions such as now(), dictGet and rand by default. Entries are per user by default. `query_cache_min_query_runs` and `_min_query_duration` gate what gets stored. Subqueries are cached only if each opts in; `query_cache_for_subqueries` arrived in 26.5. [D][S] https://clickhouse.com/docs/operations/query-cache | In 24.8, with `query_cache_tag`, which arrived in 24.8. [C] Results with a non-`throw` overflow mode are refused from 24.9. [C] | Yes [S] | **MAYBE.** For Q1 and Q2 with `query_cache_ttl` of about 15-20 s it can absorb repeat hits from many viewers of one mint, if a holder list that is up to 20 s stale is acceptable. **NO** for Q3 (background, unique ranges) and for Q5 writer probes, which must see the latest data. |
| `optimize_read_in_order` | Reads parts in sort-key order so ORDER BY ... LIMIT can stop early. Default true. [S] | Old [S] | Yes [S] | **MAYBE.** Q3 orders by (slot, event_index), which follows `mint` in the sort key, so read-in-order applies once `mint = X` is fixed. It helps only if the LIMIT 20000 cuts the read short. Check with EXPLAIN PIPELINE. |
| `read_in_order_use_virtual_row` | During an in-order read across many parts, uses the primary-index values as "virtual rows", so parts not needed for the LIMIT are never opened. Added 24.11 (off). WHERE support 25.8. JOINs 25.12. Reverse order 26.3. On by default 26.8. [S][C] | 24.11 [C] | No | **MAYBE (upgrade).** With thousands of parts this can cut Q3 reads. It has no effect without read-in-order. |
| `query_plan_read_in_order_through_join` | Keeps read-in-order through a JOIN. [S] | 25.12 [S] | No | **NO.** No joins in Q1-Q5. |
| `optimize_aggregation_in_order` | GROUP BY in sort-key order, which streams instead of building a hash table. Default false. [S] | Old [S] | Yes | **NO.** The Q1 and Q2 GROUP BY keys (owner, side, counterparty, bucket) are not a sort-key prefix after `mint`. |
| LIMIT BY | Keeps N rows per key. There is no special index optimisation for it. The cost is a hash set over the (signature, event_index) pairs that pass the filter. [K] https://clickhouse.com/docs/sql-reference/statements/select/limit-by | Old | Yes | **USE as is.** It is cheap once the WHERE is selective. It is the right replacement for FINAL here. |
| IN with literal lists | A literal set is built once and checked against the PK and skip indexes. `max_query_size` is 262,144 bytes by default and `max_ast_elements` is 50,000. [S] `use_index_for_in_with_subqueries` is on, and `use_index_for_in_with_subqueries_max_values` is 0 (no limit). [S] `transform_null_in` is false. [S] | Old | Yes | **USE, with care for Q4.** 3,000 mints at ~47 bytes each is about 140 KB, which is close to the 256 KB query limit. Pass the list as a query parameter `{mints:Array(String)}` or as an external table instead of a literal. In 26.9+, `transform_null_in = 1` lets `bloom_filter` serve IN. [C] Not needed now. |
| External tables (HTTP multipart / clickhouse-client `--external`) | Sends a temporary table with the query, usable as `IN _data` or `IN ext`. [K] https://clickhouse.com/docs/engines/table-engines/special/external-data | Old | Yes | **USE for Q4 and the Q5 probes.** It keeps big lists out of the SQL parser and out of query_log text. |
| Query parameters / prepared statements | Binds `{name:Type}` placeholders on the server. ClickHouse has no server-side prepared plans. Each call is still parsed and planned. [K] https://clickhouse.com/docs/interfaces/cli#cli-queries-with-parameters | Old | Yes | **USE.** It gives shorter query text and stable `normalized_query_hash`, but no plan caching. Parameterized views (23.1) are optional. [K] https://clickhouse.com/docs/sql-reference/statements/create/view#parameterized-view |
| Primary key with `OR` across two non-key columns | The PK can only use the `mint = X` prefix. `from_owner` and `to_owner` are not in the key, so the PK cannot help with the OR. [K] https://clickhouse.com/docs/guides/best-practices/sparse-primary-indexes | n/a | n/a | **Use a skip index.** One `bloom_filter` index declared over both columns (`INDEX owners (from_owner, to_owner) TYPE bloom_filter GRANULARITY 1`) can evaluate both IN atoms of the OR inside that one index. Status UNKNOWN until checked: run `EXPLAIN indexes = 1` before adopting it. Two separate indexes across an OR are only combined from 25.12 (`use_skip_indexes_for_disjunctions`, default on). [S] Skip indexes are evaluated per granule as it is read from 25.9, on by default 26.1 (`use_skip_indexes_on_data_read`). [S] |
| Lightweight projections (`_part_offset`) | A projection that stores only its sort key plus `_part_offset`, so it works as a secondary index into the base table. Several can prune together from 25.6. [D] https://clickhouse.com/blog/projections-secondary-indices https://clickhouse.com/docs/data-modeling/projections | 25.5 / 25.6 [D]; `optimize_use_projection_filtering` 25.6 [S] | No | **USE after upgrade** for Q1 and Q2: one projection ORDER BY (mint, from_owner), one ORDER BY (mint, to_owner). On 24.8 a full projection duplicates every column and can only serve one side of the OR, so NO on 24.8. |
| Analyzer (`allow_experimental_analyzer` / `enable_analyzer`) | The new query planner. On by default 24.3. [S] Mandatory from 26.9. [C] | 24.3 [S] | Yes, on [S] | **USE (already on).** The query condition cache and lazy materialization need it. [D][C] |
| Parallel replicas | Splits one query across replicas. Beta 24.10. [C][S] | 23.x experimental; 24.10 beta | Off | **NO.** Single node, no replicas. |
| `max_threads` 1-4 | Threads per query. With many small parts, more threads mostly add per-part overhead. [K] https://clickhouse.com/docs/operations/settings/settings#max_threads | n/a | Yes | **USE 1-2 for Q1-Q3.** The read is index-bound, not CPU-bound. Raise it only for the Q5 per-day scans. |
| `optimize_trivial_count_query` | Answers a bare `count()` from part metadata. Default true. [S] | Old | Yes | **NO.** Q5 counts have a WHERE, so this never fires. 26.9 adds `use_statistics_for_min_max_aggregation`, which is also unlikely to fire here. [C] |
| `merge_tree_min_rows_for_concurrent_read` | Minimum rows before a part's read is split across threads (default 163,840). [S] | Old | Yes | **NO.** The reads are tiny per part. Leave the default. |
| `local_filesystem_read_method` / `remote_filesystem_read_method` | Default is `pread_threadpool` for local and `threadpool` for remote. [S] | Old | Yes | **NO change.** The defaults are correct. |
| `allow_prefetched_read_pool_for_remote_filesystem` | Prefetching read pool for parts that are all on remote storage. Default true. [S] | Before 24.8 | Yes, on [S] | **NO change.** Hot data should not be on Blob. If cold-tier reads appear for Q1-Q3, the fix is the move TTL, not prefetch. |
| Filesystem cache settings per query (`enable_filesystem_cache`, `read_from_filesystem_cache_if_exists_otherwise_bypass_cache`, `filesystem_cache_skip_download_if_exceeds_per_query_cache_write_limit`) | Control whether a query reads from, or fills, the Blob-disk cache. [S] The last setting was named `skip_download_if_exceeds_query_cache` in 24.8 and renamed in 24.11. [C][S] | Before 24.8 | Yes | **MAYBE.** Set `read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1` for one-off cold scans (Q5 backfill checks), so they do not evict hot cache entries. |
| `use_uncompressed_cache` | Per query, uses the 8 GiB uncompressed cache. Default false. [S] | Old | Yes | **MAYBE.** Turn it on only for Q1 and Q2 (small, repeated reads). Off for scans. |
| Primary key cache / `prewarm_mark_cache` | `prewarm_mark_cache` loads marks on insert or merge (24.11). [C] `use_primary_key_cache` and `prewarm_primary_key_cache` arrived in 24.12. [S] | 24.11 / 24.12 | No | **MAYBE (upgrade).** It avoids mark-cache misses on fresh small parts. Less important once parts are merged. |
| Memory: `max_memory_usage`, `max_bytes_before_external_group_by` | Per-query caps and spill to disk. [S] | Old | Yes | **USE caps for Q3 and Q5.** Q1 and Q2 are small. |

## 2. Precomputation

| Feature | What it does | Version | In 24.8? | Verdict |
|---|---|---|---|---|
| Incremental MV to AggregatingMergeTree / SummingMergeTree | Runs on each inserted block and writes partial aggregates. The MV sees the raw insert, not the post-merge ReplacingMergeTree state. [K] https://clickhouse.com/docs/materialized-view/incremental-materialized-view | Old | Yes | **NO for exact flows, unless every source row is inserted exactly once.** Our writers re-insert rows (the mint_daily inflation lesson). Every re-insert would add to `sum(amount_raw)` and `count()` again. |
| `-State` / `-Merge` combinators (`sumState`, `argMaxState`, `minState`, `groupUniqArrayState`) | Store partial aggregate states, merged at query time. [K] https://clickhouse.com/docs/sql-reference/aggregate-functions/combinators | Old | Yes | **MAYBE.** `minState(block_time)`, `argMaxState(slot, amount_raw)` and `groupUniqArrayState` are idempotent under duplicate rows, so they are safe. `sum` and `count` are not. |
| Per-owner leg table (MV writes one row per leg into a ReplacingMergeTree) | An MV turns each transfer into 2 legs (owner, side, counterparty) and writes them to `ReplacingMergeTree ORDER BY (mint, owner, side, kind, counterparty, signature, event_index)`. Duplicates collapse by key on merge. Queries still use `LIMIT 1 BY signature, event_index`, or FINAL, for exactness. [K] https://clickhouse.com/docs/engines/table-engines/mergetree-family/replacingmergetree | Old | Yes | **USE for Q1 and Q2.** The read becomes "mint X, owner in 100" over sort-key ranges, instead of every mint X granule. Exactness does not depend on writer behaviour. Cost: about 2x the rows of `transfers` (48 GiB). Size it on staging first. |
| Making a sum/count MV exact | You need exactly-once input: the same `insert_deduplication_token` on every retry, `non_replicated_deduplication_window > 0` on the source (default 0) [S][D], and `deduplicate_blocks_in_dependent_materialized_views = 1` (default false in 24.8, true in 26.2) [S]. This only stops identical retried blocks. It does NOT stop a writer re-inserting the same rows in a different batch. [D] https://clickhouse.com/docs/guides/developer/deduplicating-inserts-on-retries | Before 24.8 | Yes | **MAYBE.** Only if the writer can guarantee one deterministic block per (day, batch) with a stable token. Otherwise use the leg table above. |
| Async insert dedup with MVs | Async insert dedup applies to Replicated tables only in 24.8 (per the setting's description). [S] Dedup with dependent MVs works from 26.1. [C] Dedup is unified for sync and async inserts, and on by default, in 26.2. [S][D] | 26.1 / 26.2 | Partial | **NO on 24.8.** |
| Refreshable MV | Re-runs a SELECT on a schedule and atomically swaps the target; with APPEND it inserts instead. Supports `DEPENDS ON`, `RANDOMIZE FOR` and `OFFSET`. Experimental in 24.8 (`allow_experimental_refreshable_materialized_view`, Atomic database only). [S] https://github.com/ClickHouse/ClickHouse/blob/v24.8.14.39-lts/docs/en/sql-reference/statements/create/view.md APPEND and retries arrived in 24.9. [C] Production-ready 24.10. [C] Refreshes logged in query_log from 25.4. [C] `APPEND INCREMENTAL` in 26.9. [C] Without Keeper, the last refresh time is forgotten on restart. [D] https://clickhouse.com/docs/materialized-view/refreshable-materialized-view | 23.12 experimental; 24.10 GA | Experimental | **MAYBE** for the Q5 per-day `count()/uniqExact` consistency numbers, and a Q4-style mint set, refreshed every few minutes. **NO** for Q1-Q3 (a full re-scan per refresh, and holder freshness of about 20 s). |
| Dictionaries + `dictGet` | In-memory key/value loaded from a source (CLICKHOUSE, HTTP, PostgreSQL ...). Layouts: flat, hashed, complex_key_hashed, range_hashed, cache, ssd_cache, direct. `LIFETIME(MIN, MAX)`, `invalidate_query`, `update_field` for incremental loads. [K] https://clickhouse.com/docs/sql-reference/dictionaries | Old | Yes | **MAYBE.** A good fit for a small "mint has transfers" or "known venue/kind" lookup. Not suited to flow aggregates (too big, too fresh). Note that dictGet blocks the query result cache by default. [D] |
| Join engine | Hash table kept in RAM for `JOIN` / `joinGet`. [K] https://clickhouse.com/docs/engines/table-engines/special/join | Old | Yes | **NO.** No join in Q1-Q5. It uses RAM under a 20 GB cap. |
| Set engine | Persistent in-RAM set for the right side of `IN`. [K] https://clickhouse.com/docs/engines/table-engines/special/set | Old | Yes | **MAYBE for Q4**, as `mint IN mints_with_transfers_set`. A ReplacingMergeTree table is simpler and survives restarts the same way. |
| EmbeddedRocksDB | Key/value table with fast point `get` by primary key. [K] https://clickhouse.com/docs/engines/table-engines/integrations/embedded-rocksdb | Old | Yes | **MAYBE.** A Q4 "mint -> has_transfer" point table. Not needed if a MergeTree keyed by mint is used. |
| KeeperMap | Key/value table stored in Keeper. [K] https://clickhouse.com/docs/engines/table-engines/special/keeper-map | Old | Needs Keeper | **NO.** No Keeper. |
| Memory engine | Non-persistent table in RAM. [K] https://clickhouse.com/docs/engines/table-engines/special/memory | Old | Yes | **NO.** Lost on restart, and it uses the RAM budget. |
| Projections (full) | A second sort order (or a pre-aggregation) stored inside each part, chosen automatically. [K] https://clickhouse.com/docs/data-modeling/projections | Old | Yes | **NO on 24.8** for Q1 and Q2. It doubles storage per sort order, and one projection cannot serve both sides of the OR. Lightweight `_part_offset` projections on 25.6+ are the better form (see section 1). |
| Q4 precompute: `mints_with_transfers` | An MV from `transfers WHERE kind='transfer'` into `ReplacingMergeTree ORDER BY mint` with just `mint`. Duplicates are harmless. [K] | Old | Yes | **USE.** Q4 becomes a PK lookup over a table about the size of the mint list. |

## 3. Ingest

| Feature | What it does | Version | In 24.8? | Verdict |
|---|---|---|---|---|
| Client-side batching | Each INSERT makes at least one part per partition it touches. [K] https://clickhouse.com/docs/optimize/bulk-inserts | n/a | Yes | **USE first.** Batch by day, and target 10k-1M rows per insert. Rows that span many days create many parts. |
| `async_insert` | The server buffers small inserts and flushes them together. Flush timing: `async_insert_busy_timeout_max_ms` = 200 (alias `async_insert_busy_timeout_ms`), `async_insert_use_adaptive_busy_timeout` = true since 24.2, `async_insert_max_data_size`. [S] Default off in 24.8, on in 26.2. [S][C] https://clickhouse.com/docs/optimize/asynchronous-inserts | Before 24.8 | Yes | **USE** if writers send many small inserts. Always set `wait_for_async_insert = 1` (default true) [S], so errors and durability are reported to the writer. |
| Async insert dedup (`async_insert_deduplicate`) | Dedups async insert blocks. Its 24.8 description says "in the replicated table". [S] | 24.8 Replicated only | Partial | **NO** on non-replicated 24.8. |
| Buffer engine | An in-RAM buffer table that flushes to the target. Rows are lost on a crash. [K] https://clickhouse.com/docs/engines/table-engines/special/buffer | Old | Yes | **NO.** Async insert does the same job, more safely. |
| `insert_deduplicate` + `non_replicated_deduplication_window` | Drops an identical retried block (by hash) if it falls within the last N blocks. The window is 0, meaning off, for non-replicated tables in 24.8 and on master. [S][D] From 26.2, `deduplicate_insert` replaces `insert_deduplicate`. [S] | Old | Yes, window off | **USE.** Set the window to around 1000-10000 on `pulse.transfers` and any MV target. |
| `insert_deduplication_token` | A caller-provided ID for the block, which overrides the hash. [S][D] | Before 24.8 | Yes | **USE** with a stable token, for example (writer, day, batch_seq). It needs a window > 0. |
| `deduplicate_blocks_in_dependent_materialized_views` | Applies the dedup to MV targets too. Default false in 24.8, true in 26.2. [S] | Before 24.8 | Yes | **USE** if any MV is built (Q4 or the leg table). |
| `min_insert_block_size_rows` / `_bytes` / `max_insert_block_size` | Squash or split blocks within one INSERT. Defaults: 1,048,449 rows and 256 MiB. [S] | Old | Yes | **NO change.** They do not merge separate INSERTs. Batching does. |
| Parts per insert | One part per partition per block. Daily partitions plus rows spanning days multiply the part count. In 26.8, `max_insert_threads` defaults to auto, so INSERT SELECT can make more parts. [C][S] | n/a | n/a | **USE as a design rule.** Keep each insert to 1-2 days. Watch `max_insert_threads` after an upgrade. |
| `optimize_on_insert` | Applies the engine's merge logic to the block at insert time (ReplacingMergeTree dedups inside the block). Default true. [S] Parts are written at level 1 from 25.1. [C] | Old | Yes, on | **Keep.** |
| `parts_to_delay_insert` / `parts_to_throw_insert` / `max_parts_in_total` | Back-pressure per partition: 1000, 3000 and 100000. [S] | Old | Yes | **Keep the defaults.** These are about 10x over what we have per partition. Alert on `DelayedInserts` and `RejectedInserts`. [S] |
| `min_age_to_force_merge_seconds` (+ `_on_partition_only`) | Forces old small parts in a partition to merge. Default 0, off. [S] | Before 24.8 | Yes | **USE.** It directly attacks the 2,985 small parts in closed day partitions. Note: from 25.1, both settings together ignore the max-bytes merge limit. [C] |
| Insert quorum | Replicated only. [K] https://clickhouse.com/docs/operations/settings/settings#insert_quorum | n/a | n/a | **NO.** Single node. |

## 4. Workload management

| Feature | What it does | Version | In 24.8? | Verdict |
|---|---|---|---|---|
| Settings profiles + users | Separate profiles for the interactive API user (Q1, Q2), the background user (Q3, Q4) and writers (Q5). [K] https://clickhouse.com/docs/operations/access-rights#settings-profiles-management | Old | Yes | **USE.** This is the base for every setting in this document. |
| Quotas | Limits over a time interval (queries, read rows, execution time). Per `normalized_query_hash` from 26.x. [C] [K] https://clickhouse.com/docs/operations/quotas | Old | Yes | **MAYBE.** Useful as a guard on the 43,677/day Q3 job. |
| `priority` | Lower value means higher priority. Lower-priority queries pause while higher-priority ones run. Default 0. [S] | Old | Yes | **USE.** Give the interactive Q1 and Q2 priority 1 and background Q3 priority 10. |
| `max_concurrent_queries_for_user` | Concurrency cap per user. [S] | Old | Yes | **USE** on the background user. |
| CREATE RESOURCE / CREATE WORKLOAD | SQL scheduling of IO, CPU, query slots and memory, with priority, weight and limits. [D] https://clickhouse.com/docs/operations/workload-scheduling SQL syntax 24.11. [C] CPU slot scheduling 25.4. [C] Preemptive CPU (`cpu_slot_preemption`) 25.8, default 26.1. [C] Query slots 25.6. [C] The old config sections were removed in 26.7. [C] Object-storage IO is accounted from 26.9. [C] | 24.11+ | Config-based IO scheduling only (`workload` setting exists [S]) | **USE after upgrade.** It caps background Q3 CPU so the interactive 5 s queries keep their slots. |
| `max_execution_time` + `timeout_overflow_mode` | Time limit per query. `throw` (default) fails the query; `break` returns partial results. [S] | Old | Yes | **USE `throw`** with 5 s on the interactive user. **Never `break`**: it would return incomplete holder flows silently. The query result cache refuses non-throw results from 24.9. [C] |
| Query cancellation (`KILL QUERY`, client disconnect, `cancel_http_readonly_queries_on_client_close`) | Stops a running query. [K] https://clickhouse.com/docs/sql-reference/statements/kill | Old | Yes | **USE** `cancel_http_readonly_queries_on_client_close = 1` for the API, so abandoned 20 s refreshes stop. |
| Memory overcommit | Under memory pressure, kills the query that most exceeds its guaranteed share (`memory_overcommit_ratio_denominator`, default 1 GiB since 22.5; wait 5 s). [S] [K] https://clickhouse.com/docs/operations/settings/memory-overcommit | 22.5 [S] | Yes | **USE** the defaults, with per-user `max_memory_usage` so the 20 GB cap is not hit by background work. |
| `use_concurrency_control` | Respects the server thread soft limit. Default true (true in 24.8 too). [S] | Before 24.8 | Yes | **Keep.** |

## 5. Observability

| Feature | What it gives | Version | In 24.8? | Verdict |
|---|---|---|---|---|
| `system.query_log` ProfileEvents | `SelectedParts`, `SelectedPartsTotal`, `SelectedRanges`, `SelectedMarks`, `SelectedMarksTotal`, `SelectedRows`, `SelectedBytes`, `MarkCacheHits/Misses`, `UncompressedCacheHits`, `CachedReadBufferReadFromCacheBytes` / `...FromSourceBytes` (Blob cache), `QueryCacheHits/Misses`, `AzureGetObject`, `RemoteFSPrefetchedReads`. All exist in 24.8. [S] `QueryConditionCacheHits/Misses` and `FilteringMarksWithSecondaryKeysMicroseconds` exist on master, not in 24.8. [S] | 24.8 | Yes | **USE.** This is the before/after proof for every change. Group by `normalized_query_hash`. |
| `EXPLAIN indexes = 1` / `EXPLAIN ESTIMATE` / `EXPLAIN PIPELINE` / `EXPLAIN actions = 1` | Shows parts and granules kept by partition, PK and skip index; estimated rows; the processor graph; whether PREWHERE was used. [K] https://clickhouse.com/docs/sql-reference/statements/explain | Old | Yes | **USE.** It proves whether the bloom index catches the Q1 OR, and whether Q3 reads in order. |
| `system.part_log` | Every NewPart, MergeParts and RemovePart event, with rows, size and duration. [K] https://clickhouse.com/docs/operations/system-tables/part_log | Old (needs config) | Yes | **USE.** It tracks part creation per insert and merge catch-up. |
| `system.query_views_log` | Per-MV timing and rows for each insert. [K] https://clickhouse.com/docs/operations/system-tables/query_views_log | Old (needs `log_query_views = 1`) | Yes | **USE** once any MV exists. |
| `system.query_cache` / `system.query_condition_cache` | Inspect result-cache entries (all users from 25.8 [C]). The condition cache table has a `condition` field (25.x). [C] | 23.x / 25.3 | Result cache only | **USE** if those caches are used. |
| `system.filesystem_cache` | Blob-cache segments by key and state. [K] https://clickhouse.com/docs/operations/system-tables/filesystem_cache | Old | Yes | **MAYBE.** Use it when cold reads show up. |
| `system.trace_log` | Sampling profiler (`query_profiler_real_time_period_ns`). [K] https://clickhouse.com/docs/operations/system-tables/trace_log | Old | Yes | **MAYBE.** Use it for a slow Q1 outlier. |
| `system.processors_profile_log` | Time and rows per pipeline processor (`log_processors_profiles`). [K] https://clickhouse.com/docs/operations/system-tables/processors_profile_log | Old | Yes | **MAYBE.** It shows whether LIMIT BY or ARRAY JOIN dominate after the read is fixed. |

## 6. Upgrade path

### LTS releases after 24.8

From endoflife.date (https://endoflife.date/clickhouse) [D]:

| LTS | Released | Support ends | Latest patch seen |
|---|---|---|---|
| 25.3 | 2025-03-20 | 2026-03-20 (ended) | 25.3.14.14 |
| 25.8 | 2025-08-29 | 2026-08-29 (ended) | 25.8.33.6 |
| 26.3 | 2026-03-26 | 2027-03-26 | 26.3.57.12 |
| 26.8 | 2026-08-27 | 2027-08-27 | 26.8.32.14 |

24.8 is out of support. Aiven documents that 25.3 must step through 25.8 before 26.3 (https://aiven.io/docs/products/clickhouse/reference/upgrade-to-26-3) [D]. A stepped path 24.8 -> 25.3 -> 25.8 -> 26.3 -> 26.8 is the safe reading. A direct 24.8 -> 26.8 path is UNKNOWN; do not assume it.

### Backward-incompatible changes that touch this server

| Version | Change | Impact here |
|---|---|---|
| 24.10 | PREWHERE condition reordering on by default. [C] | Low. |
| 24.11 | `skip_download_if_exceeds_query_cache` renamed to `filesystem_cache_skip_download_if_exceeds_per_query_cache_write_limit`. [C] | Rename it in profiles. |
| 25.2 | Unknown cache config keys now raise an error. [C] `async_load_databases` on by default. [C] | Check the storage/cache XML before boot. This relates to the storage.xml outage lesson. |
| 25.3 | Parallel replicas off when the analyzer is off. [C] | None. |
| 25.5 | `allow_dynamic_cache_resize` default false. [C] | Low. |
| 25.6 | `use_skip_indexes_if_final` (+ exact mode) on by default. [C][S] | Only matters if FINAL is used. |
| 25.8 | New Azure HTTP client on by default; revert with `azure_sdk_use_native_client=false`. [C] `write_marks_for_substreams_in_compact_parts` on, so servers below 25.5 cannot read new compact parts (no downgrade below 25.5). [C] `concurrent_threads_scheduler = fair_round_robin`. [C] | Test Blob reads and writes on staging. Treat downgrade as impossible after 25.8. |
| 25.10 | `storage_metadata_write_full_object_key` always on, forward-compatible only within 25.x+. [C] `cache_hits_threshold` removed from the filesystem cache. [C] | Object-storage metadata format change: no downgrade before 25.x. Remove `cache_hits_threshold` from config if present. |
| 25.11 | String `with_size_stream` serialization on, so no downgrade below 25.10. [C] `keep_free_space_remove_batch` 10 -> 100. [C] | Downgrade barrier. |
| 25.12 | ReplacingMergeTree with empty ORDER BY rejected. [C] JSON advanced shared data, so no downgrade below 25.8. [C] | None for our ORDER BY. |
| 26.1 | Preemptive CPU scheduling by default; `concurrent_threads_scheduler = max_min_fair`. [C] Index filenames escaped. [C] | Low. |
| 26.2 / 26.3 | **`async_insert` on by default** [S][C]. **`deduplicate_insert = enable`** for sync and async inserts [S][D]. `deduplicate_blocks_in_dependent_materialized_views` true. [S] Setting `insert_deduplicate = 0` alone no longer disables dedup. [D] Serialization versions propagate to nested types (no rollback). [C] | **High.** Writer behaviour changes silently: inserts are buffered and retried blocks are dropped. Pin `compatibility` or explicit values in profiles before the upgrade. |
| 26.7 | Insert dedup hash unified. The server refuses to start with a legacy `insert_deduplication_version`, and upgrading needs a hop through a release supporting `compatible_double_hashes` for at least `non_replicated_deduplication_window` inserts. [C] `resources` / `workload_classifiers` config sections removed. [C] AggregatingMergeTree rejects columns outside the key that are not aggregate states. [C] S3 user-SQL default credentials change. [C] | Check before any 26.7+ hop. Set any MV target schema correctly. |
| 26.8 | `max_insert_threads` = auto (more parts from INSERT SELECT). [C][S] `read_in_order_use_virtual_row` on. [S] | Set `max_insert_threads = 1` for backfills. |
| 26.9 (not LTS) | Default codec LZ4 -> ZSTD(3) for parts of 100 MB and up. [C] `read_resource` / `write_resource` disk options removed. [C] Analyzer cannot be disabled. [C] | Note for a later hop. Not in 26.8. |

### Most valuable gains from upgrading, for this workload

| Rank | Feature | First version | Why it matters here |
|---|---|---|---|
| 1 | Query condition cache | 25.3 (default 25.4); improved 25.10 and 26.x [S][C] | Q1 and Q2 repeat the same mint and owner condition every ~20 s. After the first run, non-matching granules in every old part are skipped. That attacks the 9.3 M-row floor directly, with no schema change. Only new parts are read in full. |
| 2 | Lightweight `_part_offset` projections on owners | 25.5 / 25.6 [D] | They give real owner indexes for both sides of the Q1 OR and for Q2, without copying the 48 GiB table. |
| 3 | Skip indexes across OR (`use_skip_indexes_for_disjunctions`) and evaluated during the read | 25.12 / 26.1 [S] | Two plain bloom indexes (one per owner column) then work for Q1's OR. |
| 4 | Workload scheduling with CPU and query slots | 24.11 SQL, 25.4 CPU, 25.6 slots [C] | Keeps the 43,677/day Q3 job from starving the 5 s interactive path. |
| 5 | `read_in_order_use_virtual_row` (WHERE support 25.8, default on 26.8) | 24.11 [C][S] | Q3's ordered LIMIT over many parts opens fewer parts. |
| 6 | Lazy materialization (limit 10000 from 25.12) | 25.4 [S] | Small gain for Q3 only. |
| 7 | Lightweight updates (`UPDATE ... SET`) | 25.7; beta 25.8 [C][S] | Not needed: the writers replace rows by insert. Listed only for completeness. |
| 8 | Text index (GA 26.2) | 25.x experimental; GA 26.2 [S] | Not needed: owners are exact-match addresses, so a bloom filter or projection fits better. |

Recommended target: **26.8 LTS** (supported to 2027-08), reached stepwise. Before the first hop, pin `compatibility` (or explicit `async_insert = 0`, `deduplicate_insert`, `max_insert_threads = 1`) in every profile. After each hop, re-run the Q1-Q5 `query_log` ProfileEvents comparison.
