# ClickHouse design experiments on the TESTING cluster (ft-1) — 2026-09-30

Environment: AKS `staging` (rg `trenchers-testing`), namespace `ft-1`, StatefulSet `clickhouse` (image `altinity/clickhouse-server:25.3.8.10042.altinitystable`), PVC `ch-data-clickhouse-0` 128 Gi, container limits cpu 2 / mem 8Gi (requests 1 / 7Gi), node `aks-ft1data-32586430-vmss000004` (4 vCPU, 16 GiB). Started 2026-09-30 14:45Z.

**IMPORTANT: this server is ClickHouse 25.3.8 (Altinity stable); production runs 24.8.14.39. Every conclusion below is "25.3 measured" and must be re-checked on 24.8 before it is relied on for prod.**

All SQL was run through `kubectl -n ft-1 exec clickhouse-0 -c clickhouse -- clickhouse-client` (helper `CH`). Every command and its raw output is recorded below in order.

## Step 1 — bring-up and inventory

```
$ kubectl -n ft-1 scale sts/clickhouse --replicas=1        # 14:45:14Z
$ kubectl -n ft-1 rollout status sts/clickhouse --timeout=15m
partitioned roll out complete: 1 new pods have been updated...   # 14:47:07Z, pod Running 2/2 after 114 s (node pool scaled from 0 in < 2 min)
```

#### SELECT version()
```sql
SELECT version()
```
```
25.3.8.10042.altinitystable
```

#### system.disks
```sql
SELECT name, path, formatReadableSize(free_space) free, formatReadableSize(total_space) total, formatReadableSize(unreserved_space) unreserved FROM system.disks FORMAT PrettyCompactMonoBlock
```
```
   ┌─name────┬─path─────────────────┬─free──────┬─total──────┬─unreserved─┐
1. │ default │ /var/lib/clickhouse/ │ 19.78 GiB │ 125.43 GiB │ 18.72 GiB  │
   └─────────┴──────────────────────┴───────────┴────────────┴────────────┘
```

#### storage policies
```sql
SELECT policy_name, volume_name, disks FROM system.storage_policies FORMAT PrettyCompactMonoBlock
```
```
   ┌─policy_name─┬─volume_name─┬─disks───────┐
1. │ default     │ default     │ ['default'] │
   └─────────────┴─────────────┴─────────────┘
```

#### pulse tables by size
```sql
SELECT name, engine, sorting_key, partition_key, total_rows, formatReadableSize(total_bytes) sz FROM system.tables WHERE database='pulse' ORDER BY total_bytes DESC LIMIT 30 FORMAT PrettyCompactMonoBlock
```
```
    ┌─name──────────────────────────┬─engine───────────────┬─sorting_key─────────────────────────────────┬─partition_key────────────┬─total_rows─┬─sz─────────┐
 1. │ trades                        │ ReplacingMergeTree   │ mint, slot, signature, event_index          │ toYYYYMMDD(block_time)   │  316630020 │ 32.10 GiB  │
 2. │ trades_v2                     │ ReplacingMergeTree   │ slot, signature, event_index                │ toYYYYMMDD(block_time)   │  202052377 │ 32.00 GiB  │
 3. │ trades_recent                 │ ReplacingMergeTree   │ slot, signature, event_index                │ toYYYYMMDD(block_time)   │   46905930 │ 6.33 GiB   │
 4. │ candles_1s                    │ AggregatingMergeTree │ mint, ts                                    │ toYYYYMMDD(ts)           │   99701575 │ 5.97 GiB   │
 5. │ transfers                     │ ReplacingMergeTree   │ mint, slot, signature, event_index          │ toYYYYMMDD(block_time)   │   44416408 │ 4.23 GiB   │
 6. │ trader_pnl_daily              │ AggregatingMergeTree │ mint, trader, day                           │ toYYYYMM(day)            │   48442476 │ 3.33 GiB   │
 7. │ trades_unpriced               │ ReplacingMergeTree   │ reason, mint, slot, signature, event_index  │ toYYYYMMDD(block_time)   │   22899120 │ 2.15 GiB   │
 8. │ candles_1m                    │ AggregatingMergeTree │ mint, ts                                    │ toYYYYMMDD(ts)           │   12366064 │ 839.32 MiB │
 9. │ token_card                    │ ReplacingMergeTree   │ chain, mint                                 │ tuple()                  │    1561717 │ 319.25 MiB │
10. │ mint_daily                    │ AggregatingMergeTree │ mint, day                                   │ toYYYYMM(day)            │    1141361 │ 290.38 MiB │
11. │ creates                       │ ReplacingMergeTree   │ mint                                        │ tuple()                  │     992098 │ 260.46 MiB │
12. │ cohorts                       │ ReplacingMergeTree   │ mint                                        │                          │     287611 │ 77.24 MiB  │
13. │ mint_price_summary            │ AggregatingMergeTree │ mint                                        │ tuple()                  │    1127092 │ 62.47 MiB  │
14. │ slot_expected                 │ ReplacingMergeTree   │ slot, writer_epoch                          │ toYYYYMMDD(flushed_at)   │    4208249 │ 52.61 MiB  │
15. │ holder_snapshots              │ ReplacingMergeTree   │ mint, ts                                    │                          │     108967 │ 42.48 MiB  │
16. │ fee_claims                    │ MergeTree            │ claimer, block_time, signature, event_index │                          │     351877 │ 31.65 MiB  │
17. │ wallet_links                  │ ReplacingMergeTree   │ wallet                                      │                          │     248819 │ 19.66 MiB  │
18. │ pools                         │ ReplacingMergeTree   │ mint, venue, pool                           │                          │     148210 │ 13.79 MiB  │
19. │ graduations                   │ ReplacingMergeTree   │ mint                                        │ tuple()                  │      72478 │ 10.13 MiB  │
20. │ coverage                      │ ReplacingMergeTree   │ mint                                        │                          │     145775 │ 8.66 MiB   │
21. │ dex_checked                   │ ReplacingMergeTree   │ mint                                        │                          │      68428 │ 2.41 MiB   │
22. │ ingest_breaks                 │ ReplacingMergeTree   │ kind, slot_from, slot_to                    │ tuple()                  │      85071 │ 2.23 MiB   │
23. │ exec_fee_inflated             │ ReplacingMergeTree   │ mint                                        │ tuple()                  │       4372 │ 236.96 KiB │
24. │ txs_undecodable               │ ReplacingMergeTree   │ venue, window_start                         │ toYYYYMMDD(window_start) │        130 │ 208.23 KiB │
25. │ dex_orders                    │ MergeTree            │ mint, order_type, payment_at, observed_at   │                          │      10201 │ 169.53 KiB │
26. │ venue_reconciler_price_events │ MergeTree            │ mint, observed_at                           │                          │       2890 │ 167.00 KiB │
27. │ token_boosts                  │ MergeTree            │ mint, payment_at, boost_id                  │                          │       9820 │ 75.70 KiB  │
28. │ shed_ranges                   │ ReplacingMergeTree   │ `table`, partition, min_slot, reason        │ toYYYYMM(shed_at)        │       4616 │ 74.58 KiB  │
29. │ mint_daily_repair_pending     │ ReplacingMergeTree   │ mint, day                                   │ tuple()                  │        635 │ 30.83 KiB  │
30. │ token_card_backfill_ledger    │ ReplacingMergeTree   │ unit                                        │                          │         78 │ 1.38 KiB   │
    └───────────────────────────────┴──────────────────────┴─────────────────────────────────────────────┴──────────────────────────┴────────────┴────────────┘
```

#### pulse.trades DDL
```sql
SHOW CREATE TABLE pulse.trades FORMAT TSVRaw
```
```
CREATE TABLE pulse.trades
(
    `block_time` DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    `slot` UInt64,
    `signature` String CODEC(ZSTD(1)),
    `event_index` Int32,
    `mint` String,
    `trader` String CODEC(ZSTD(1)),
    `creator` String,
    `side` LowCardinality(String),
    `ix_name` LowCardinality(String),
    `sol_amount_lamports` UInt64,
    `token_amount_raw` UInt64,
    `token_decimals` UInt8 DEFAULT 0,
    `token_decimals_known` UInt8 DEFAULT 0,
    `token_decimals_authority` UInt8 DEFAULT 0,
    `token_decimals_source` LowCardinality(String) DEFAULT 'unknown',
    `fee_lamports` UInt64,
    `creator_fee_lamports` UInt64,
    `buyback_fee_lamports` UInt64,
    `is_mayhem` UInt8,
    `virtual_sol_reserves` UInt64,
    `virtual_token_reserves` UInt64,
    `real_sol_reserves` UInt64,
    `real_token_reserves` UInt64,
    `ingest_time` DateTime64(3, 'UTC') MATERIALIZED now64(3),
    `venue` LowCardinality(String) DEFAULT 'pump.fun',
    `writer_epoch` UInt64 DEFAULT 0,
    `network_fee_lamports` UInt64 DEFAULT 0,
    `counted_tip_lamports` UInt64 DEFAULT 0,
    `router_fee_gross_lamports` UInt64 DEFAULT 0,
    `pool` String DEFAULT '',
    INDEX idx_trader trader TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_slot slot TYPE minmax GRANULARITY 1
)
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (mint, slot, signature, event_index)
TTL toDateTime(block_time) + toIntervalDay(30)
SETTINGS index_granularity = 8192, max_suspicious_broken_parts = 1000, non_replicated_deduplication_window = 1000, ttl_only_drop_parts = 1
```

#### pulse.trades active partitions
```sql
SELECT partition, count() parts, sum(rows) rows, formatReadableSize(sum(bytes_on_disk)) disk, formatReadableSize(sum(data_uncompressed_bytes)) unc FROM system.parts WHERE database='pulse' AND table='trades' AND active GROUP BY partition ORDER BY partition DESC FORMAT PrettyCompactMonoBlock
```
```
    ┌─partition─┬─parts─┬─────rows─┬─disk───────┬─unc────────┐
 1. │ 20260925  │     5 │  8284607 │ 941.38 MiB │ 2.71 GiB   │
 2. │ 20260924  │     8 │ 23475630 │ 2.58 GiB   │ 7.67 GiB   │
 3. │ 20260923  │     5 │ 18740690 │ 2.02 GiB   │ 6.16 GiB   │
 4. │ 20260922  │     6 │ 19897621 │ 2.15 GiB   │ 6.44 GiB   │
 5. │ 20260921  │     7 │ 16144227 │ 1.74 GiB   │ 5.29 GiB   │
 6. │ 20260920  │    10 │ 23418042 │ 2.50 GiB   │ 7.63 GiB   │
 7. │ 20260919  │     6 │ 20463909 │ 2.23 GiB   │ 6.40 GiB   │
 8. │ 20260918  │     2 │  4814049 │ 566.53 MiB │ 1.47 GiB   │
 9. │ 20260917  │     3 │  8214163 │ 841.69 MiB │ 2.30 GiB   │
10. │ 20260916  │     2 │ 17364118 │ 1.73 GiB   │ 4.86 GiB   │
11. │ 20260915  │     3 │ 18316329 │ 1.76 GiB   │ 5.11 GiB   │
12. │ 20260914  │     3 │ 19392620 │ 1.84 GiB   │ 5.37 GiB   │
13. │ 20260913  │     3 │ 18783973 │ 1.79 GiB   │ 5.06 GiB   │
14. │ 20260912  │     2 │ 18548252 │ 1.78 GiB   │ 5.01 GiB   │
15. │ 20260911  │     2 │ 19342386 │ 1.84 GiB   │ 5.37 GiB   │
16. │ 20260910  │     3 │ 18976231 │ 1.81 GiB   │ 5.28 GiB   │
17. │ 20260909  │     3 │ 19588658 │ 1.85 GiB   │ 5.46 GiB   │
18. │ 20260908  │     2 │ 17409197 │ 1.65 GiB   │ 4.86 GiB   │
19. │ 20260907  │     3 │  5421668 │ 546.59 MiB │ 1.52 GiB   │
20. │ 20260906  │     2 │     4649 │ 502.68 KiB │ 1.34 MiB   │
21. │ 20260905  │     1 │     6823 │ 715.38 KiB │ 1.96 MiB   │
22. │ 20260904  │     2 │     6059 │ 636.38 KiB │ 1.79 MiB   │
23. │ 20260903  │     1 │     3322 │ 354.45 KiB │ 987.41 KiB │
24. │ 20260902  │     2 │     2614 │ 288.80 KiB │ 785.83 KiB │
25. │ 20260901  │     2 │     6924 │ 733.70 KiB │ 2.02 MiB   │
26. │ 20260831  │     2 │     2871 │ 308.61 KiB │ 825.49 KiB │
27. │ 20260830  │     1 │      249 │ 34.70 KiB  │ 71.13 KiB  │
28. │ 20260827  │     2 │      139 │ 24.07 KiB  │ 44.88 KiB  │
    └───────────┴───────┴──────────┴────────────┴────────────┘
```

#### server defaults
```sql
SELECT getSetting('max_threads') max_threads, formatReadableSize(getSetting('max_memory_usage')) max_memory_usage
```
```
4	1.86 GiB
```

#### background activity check
```sql
SELECT 'merges' k, count() c, formatReadableSize(sum(total_size_bytes_compressed)) sz FROM system.merges UNION ALL SELECT 'queries', count(), '' FROM system.processes UNION ALL SELECT 'mutations', count(), '' FROM system.mutations WHERE NOT is_done FORMAT PrettyCompactMonoBlock
```
```
   ┌─k─────────┬─c─┬─sz─────┐
1. │ queries   │ 1 │        │
2. │ merges    │ 0 │ 0.00 B │
3. │ mutations │ 0 │        │
   └───────────┴───┴────────┘
```

#### recent inserts (last 10 min)
```sql
SELECT user, client_name, http_user_agent, count() n, sum(written_rows) rows, formatReadableSize(sum(written_bytes)) b, arrayStringConcat(groupUniqArray(3)(tables)) FROM system.query_log WHERE event_time > now()-600 AND type='QueryFinish' AND query_kind='Insert' GROUP BY 1,2,3 ORDER BY n DESC LIMIT 10 FORMAT PrettyCompactMonoBlock
```
```

```

#### parts modified last 10 min
```sql
SELECT database, table, count() parts, formatReadableSize(sum(bytes_on_disk)) sz FROM system.parts WHERE active AND modification_time > now()-600 GROUP BY 1,2 ORDER BY 3 DESC LIMIT 15 FORMAT PrettyCompactMonoBlock
```
```
    ┌─database─┬─table───────────────────┬─parts─┬─sz─────────┐
 1. │ pulse    │ candles_1s              │    10 │ 1.04 GiB   │
 2. │ system   │ trace_log               │     6 │ 25.72 MiB  │
 3. │ system   │ latency_log             │     6 │ 6.09 MiB   │
 4. │ pulse    │ candles_1m              │     6 │ 131.37 MiB │
 5. │ system   │ text_log                │     6 │ 6.75 MiB   │
 6. │ pulse    │ trades_unpriced         │     6 │ 195.64 MiB │
 7. │ pulse    │ transfers               │     6 │ 500.62 MiB │
 8. │ system   │ asynchronous_metric_log │     5 │ 465.53 KiB │
 9. │ pulse    │ trades                  │     5 │ 208.09 MiB │
10. │ pulse    │ trades_v2               │     4 │ 160.03 MiB │
11. │ system   │ metric_log              │     4 │ 3.85 MiB   │
12. │ system   │ processors_profile_log  │     3 │ 961.77 MiB │
13. │ system   │ query_log               │     3 │ 559.88 MiB │
14. │ system   │ error_log               │     2 │ 249.46 KiB │
15. │ pulse    │ slot_expected           │     2 │ 8.11 MiB   │
    └──────────┴─────────────────────────┴───────┴────────────┘
```

#### disk now
```sql
SELECT formatReadableSize(free_space) free, formatReadableSize(unreserved_space) unreserved FROM system.disks
```
```
19.70 GiB	19.70 GiB
```

Observations after bring-up: `ft-1` contains only the `clickhouse-0` pod (no indexer/writers). Free space fell 23.5 -> 19.7 GiB in the first 5 minutes due to post-restart background merges (`system.merges` empty afterwards, no INSERTs in `system.query_log`); it then stabilised at 19.70 GiB.

## T1 — partition granularity (day vs month) vs single-mint read floor

Preconditions: `pulse.trades` exists, sorting key `(mint, slot, signature, event_index)` (mint-first), 316.6 M rows, 32.1 GiB -> T1 RUNS.

Deviation from the brief (recorded, not hidden):
- The brief asks for the newest 45 day partitions. The table has `TTL block_time + 30 DAY`, so only 28 partitions exist and only **19 (20260907..20260925) carry real data** (the older ones hold 139..6924 rows each). Window used: `20260907..20260925` (19 days), i.e. everything that exists.
- Those 19 days are ~32 GiB compressed, and only 19.7 GiB is free. Two full copies plus OPTIMIZE headroom do not fit. Instead of shortening the window (which would destroy the partition-count dimension T1 is about), I keep all 19 days and take a deterministic **1/8 subset of mints: `cityHash64(mint) % 8 = 0`**. Every selected mint keeps its complete trade history, so per-mint parts/marks/rows behaviour is unchanged; only the number of mints per partition (and thus marks per part) is ~8x smaller than the full table.
- The `TTL` clause is dropped from the bench copies so nothing expires mid-test; everything else (codecs, skip indexes, ReplacingMergeTree(block_time), settings) is identical.

#### create bench db + tables
```sql
CREATE DATABASE IF NOT EXISTS bench;
CREATE TABLE bench.trades_day AS pulse.trades ENGINE = ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time) ORDER BY (mint, slot, signature, event_index) SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 0;
CREATE TABLE bench.trades_month AS pulse.trades ENGINE = ReplacingMergeTree(block_time) PARTITION BY toYYYYMM(block_time) ORDER BY (mint, slot, signature, event_index) SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 0;
```
```

```

#### verify bench DDL
```sql
SELECT name, engine, sorting_key, partition_key, engine_full FROM system.tables WHERE database='bench' FORMAT Vertical
```
```
Row 1:
──────
name:          trades_day
engine:        ReplacingMergeTree
sorting_key:   mint, slot, signature, event_index
partition_key: toYYYYMMDD(block_time)
engine_full:   ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time) ORDER BY (mint, slot, signature, event_index) SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 0

Row 2:
──────
name:          trades_month
engine:        ReplacingMergeTree
sorting_key:   mint, slot, signature, event_index
partition_key: toYYYYMM(block_time)
engine_full:   ReplacingMergeTree(block_time) PARTITION BY toYYYYMM(block_time) ORDER BY (mint, slot, signature, event_index) SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 0
```

#### sample size estimate
```sql
SELECT count() rows, uniqExact(mint) mints, formatReadableSize(sum(length(signature)+length(trader)+length(mint)+length(creator)+8*20)) raw_est FROM pulse.trades WHERE toYYYYMMDD(block_time) BETWEEN 20260907 AND 20260925 AND cityHash64(mint)%8=0 SETTINGS max_threads=2
```
```
Received exception from server (version 25.3.8):
Code: 159. DB::Exception: Received from localhost:9000. DB::Exception: Timeout exceeded: elapsed 60007.384933 ms, maximum: 60000 ms. (TIMEOUT_EXCEEDED)
(query: SELECT count() rows, uniqExact(mint) mints, formatReadableSize(sum(length(signature)+length(trader)+length(mint)+length(creator)+8*20)) raw_est FROM pulse.trades WHERE toYYYYMMDD(block_time) BETWEEN 20260907 AND 20260925 AND cityHash64(mint)%8=0 SETTINGS max_threads=2)
command terminated with exit code 159
(rc=159)
```

T1 fill bench.trades_day started 2026-09-30T14:51:09Z

#### running queries
```sql
SELECT query_id, elapsed, substring(query,1,80) FROM system.processes WHERE query NOT LIKE '%system.processes%' FORMAT PrettyCompactMonoBlock
```
```
   ┌─query_id─────────────────────────────┬──elapsed─┬─substring(query, 1, 80)──────────────────────────────────────────────────────────┐
1. │ aeeae0ad-21bc-46ac-9950-037f33aa2b4e │ 21.55801 │ INSERT INTO bench.trades_day SELECT * FROM pulse.trades WHERE toYYYYMMDD(block_t │
   └──────────────────────────────────────┴──────────┴──────────────────────────────────────────────────────────────────────────────────┘
```

#### server profile limits
```sql
SELECT name, value, changed FROM system.settings WHERE name IN ('max_execution_time','max_memory_usage','max_threads','max_insert_threads','readonly') FORMAT PrettyCompactMonoBlock
```
```
   ┌─name───────────────┬─value──────┬─changed─┐
1. │ max_insert_threads │ 0          │       0 │
2. │ max_threads        │ 4          │       1 │
3. │ max_execution_time │ 60         │       1 │
4. │ readonly           │ 0          │       0 │
5. │ max_memory_usage   │ 2000000000 │       1 │
   └────────────────────┴────────────┴─────────┘
```

#### kill running fill queries
```sql
KILL QUERY WHERE query LIKE 'INSERT INTO bench.trades%' SYNC
```
```
finished	aeeae0ad-21bc-46ac-9950-037f33aa2b4e	trenchers	INSERT INTO bench.trades_day SELECT * FROM pulse.trades WHERE toYYYYMMDD(block_time) BETWEEN 20260907 AND 20260925 AND cityHash64(mint)%8=0 SETTINGS max_threads=2, max_insert_threads=2, max_memory_usage=5000000000, log_comment=\'t1_fill_day\'
```

#### truncate partial fills
```sql
TRUNCATE TABLE bench.trades_day; TRUNCATE TABLE bench.trades_month
```
```

```

NOTE: the server profile enforces max_execution_time=60 s (changed=1) and max_memory_usage=2e9. The first fill attempt was killed; fills truncated and restarted with max_execution_time=0. The sample-size estimate query timed out for the same reason and is replaced by counts measured on the bench tables after the fill.

T1 fill bench.trades_day started 2026-09-30T14:51:55Z

#### running queries
```sql
SELECT elapsed, substring(query,1,60) FROM system.processes WHERE query LIKE 'INSERT%' FORMAT PrettyCompactMonoBlock
```
```
   ┌──elapsed─┬─substring(query, 1, 60)──────────────────────────────────────┐
1. │ 5.150307 │ INSERT INTO bench.trades_day SELECT * FROM pulse.trades WHER │
   └──────────┴──────────────────────────────────────────────────────────────┘
```

## T2 — MV dedup with insert_deduplication_token on NON-replicated tables (run while the T1 fill was in progress)

#### T2 setup
```sql
CREATE TABLE bench.src (k UInt64, v UInt64) ENGINE=MergeTree ORDER BY k SETTINGS non_replicated_deduplication_window=100;
CREATE TABLE bench.agg (k UInt64, s SimpleAggregateFunction(sum, UInt64)) ENGINE=AggregatingMergeTree ORDER BY k SETTINGS non_replicated_deduplication_window=100;
CREATE TABLE bench.agg2 (k UInt64, s SimpleAggregateFunction(sum, UInt64)) ENGINE=AggregatingMergeTree ORDER BY k SETTINGS non_replicated_deduplication_window=100;
CREATE MATERIALIZED VIEW bench.mv_src_agg TO bench.agg AS SELECT k, sum(v) AS s FROM bench.src GROUP BY k;
CREATE MATERIALIZED VIEW bench.mv_agg_agg2 TO bench.agg2 AS SELECT k, sum(s) AS s FROM bench.agg GROUP BY k;
```
```

```

#### T2(i) insert #1 tok1, dedup_in_mv=1
```sql
INSERT INTO bench.src SELECT number, 1 FROM numbers(1000) SETTINGS insert_deduplication_token='tok1', deduplicate_blocks_in_dependent_materialized_views=1, log_comment='t2_i_1'
```
```

```

#### state after (i)#1
```sql
SELECT (SELECT count() FROM bench.src) src_rows, (SELECT sum(v) FROM bench.src) src_sum, (SELECT count() FROM bench.agg) agg_rows, (SELECT sum(s) FROM bench.agg) agg_sum, (SELECT count() FROM bench.agg2) agg2_rows, (SELECT sum(s) FROM bench.agg2) agg2_sum FORMAT PrettyCompactMonoBlock
```
```
   ┌─src_rows─┬─src_sum─┬─agg_rows─┬─agg_sum─┬─agg2_rows─┬─agg2_sum─┐
1. │     1000 │    1000 │     1000 │    1000 │      1000 │     1000 │
   └──────────┴─────────┴──────────┴─────────┴───────────┴──────────┘
```

#### T2(i) insert #2 identical, tok1, dedup_in_mv=1
```sql
INSERT INTO bench.src SELECT number, 1 FROM numbers(1000) SETTINGS insert_deduplication_token='tok1', deduplicate_blocks_in_dependent_materialized_views=1, log_comment='t2_i_2'
```
```

```

#### state after (i)#2 (expect src 1000 / agg 1000 / agg2 1000 unchanged)
```sql
SELECT (SELECT count() FROM bench.src) src_rows, (SELECT sum(v) FROM bench.src) src_sum, (SELECT count() FROM bench.agg) agg_rows, (SELECT sum(s) FROM bench.agg) agg_sum, (SELECT count() FROM bench.agg2) agg2_rows, (SELECT sum(s) FROM bench.agg2) agg2_sum FORMAT PrettyCompactMonoBlock
```
```
   ┌─src_rows─┬─src_sum─┬─agg_rows─┬─agg_sum─┬─agg2_rows─┬─agg2_sum─┐
1. │     1000 │    1000 │     1000 │    1000 │      1000 │     1000 │
   └──────────┴─────────┴──────────┴─────────┴───────────┴──────────┘
```

#### T2(ii) insert #1 tok2, dedup_in_mv=0
```sql
INSERT INTO bench.src SELECT number+1000, 1 FROM numbers(1000) SETTINGS insert_deduplication_token='tok2', deduplicate_blocks_in_dependent_materialized_views=0, log_comment='t2_ii_1'
```
```

```

#### state after (ii)#1
```sql
SELECT (SELECT count() FROM bench.src) src_rows, (SELECT sum(v) FROM bench.src) src_sum, (SELECT count() FROM bench.agg) agg_rows, (SELECT sum(s) FROM bench.agg) agg_sum, (SELECT count() FROM bench.agg2) agg2_rows, (SELECT sum(s) FROM bench.agg2) agg2_sum FORMAT PrettyCompactMonoBlock
```
```
   ┌─src_rows─┬─src_sum─┬─agg_rows─┬─agg_sum─┬─agg2_rows─┬─agg2_sum─┐
1. │     2000 │    2000 │     2000 │    2000 │      2000 │     2000 │
   └──────────┴─────────┴──────────┴─────────┴───────────┴──────────┘
```

#### T2(ii) insert #2 identical, tok2, dedup_in_mv=0
```sql
INSERT INTO bench.src SELECT number+1000, 1 FROM numbers(1000) SETTINGS insert_deduplication_token='tok2', deduplicate_blocks_in_dependent_materialized_views=0, log_comment='t2_ii_2'
```
```

```

#### state after (ii)#2 (brief expects src unchanged 2000, agg doubled for keys 1000..1999)
```sql
SELECT (SELECT count() FROM bench.src) src_rows, (SELECT sum(v) FROM bench.src) src_sum, (SELECT count() FROM bench.agg) agg_rows, (SELECT sum(s) FROM bench.agg) agg_sum, (SELECT count() FROM bench.agg2) agg2_rows, (SELECT sum(s) FROM bench.agg2) agg2_sum FORMAT PrettyCompactMonoBlock
```
```
   ┌─src_rows─┬─src_sum─┬─agg_rows─┬─agg_sum─┬─agg2_rows─┬─agg2_sum─┐
1. │     2000 │    2000 │     3000 │    3000 │      3000 │     3000 │
   └──────────┴─────────┴──────────┴─────────┴───────────┴──────────┘
```

#### T2(iii) different bytes (v=2), same token tok1
```sql
INSERT INTO bench.src SELECT number, 2 FROM numbers(1000) SETTINGS insert_deduplication_token='tok1', deduplicate_blocks_in_dependent_materialized_views=1, log_comment='t2_iii'
```
```

```

#### state after (iii) (if src still 2000 rows, the insert was dropped on token alone)
```sql
SELECT (SELECT count() FROM bench.src) src_rows, (SELECT sum(v) FROM bench.src) src_sum, (SELECT count() FROM bench.agg) agg_rows, (SELECT sum(s) FROM bench.agg) agg_sum, (SELECT count() FROM bench.agg2) agg2_rows, (SELECT sum(s) FROM bench.agg2) agg2_sum FORMAT PrettyCompactMonoBlock
```
```
   ┌─src_rows─┬─src_sum─┬─agg_rows─┬─agg_sum─┬─agg2_rows─┬─agg2_sum─┐
1. │     2000 │    2000 │     3000 │    3000 │      3000 │     3000 │
   └──────────┴─────────┴──────────┴─────────┴───────────┴──────────┘
```

#### T2(iv) same bytes, NO token, #1
```sql
INSERT INTO bench.src SELECT number+2000, 1 FROM numbers(1000) SETTINGS log_comment='t2_iv_1'
```
```

```

#### T2(iv) same bytes, NO token, #2
```sql
INSERT INTO bench.src SELECT number+2000, 1 FROM numbers(1000) SETTINGS log_comment='t2_iv_2'
```
```

```

#### state after (iv) (src 3000 => hash-dedup dropped #2; 4000 => not dropped)
```sql
SELECT (SELECT count() FROM bench.src) src_rows, (SELECT sum(v) FROM bench.src) src_sum, (SELECT count() FROM bench.agg) agg_rows, (SELECT sum(s) FROM bench.agg) agg_sum, (SELECT count() FROM bench.agg2) agg2_rows, (SELECT sum(s) FROM bench.agg2) agg2_sum FORMAT PrettyCompactMonoBlock
```
```
   ┌─src_rows─┬─src_sum─┬─agg_rows─┬─agg_sum─┬─agg2_rows─┬─agg2_sum─┐
1. │     3000 │    3000 │     5000 │    5000 │      5000 │     5000 │
   └──────────┴─────────┴──────────┴─────────┴───────────┴──────────┘
```

#### T2(v) 3M rows, max_insert_block_size=1e6, tok5, #1
```sql
INSERT INTO bench.src SELECT number+10000, 1 FROM numbers(3000000) SETTINGS max_insert_block_size=1000000, max_block_size=1000000, min_insert_block_size_rows=1000000, min_insert_block_size_bytes=0, insert_deduplication_token='tok5', deduplicate_blocks_in_dependent_materialized_views=1, log_comment='t2_v_1'
```
```

```

#### parts written by (v)#1
```sql
SYSTEM FLUSH LOGS; SELECT table, count() parts, sum(rows) rows FROM system.part_log WHERE database='bench' AND event_type='NewPart' AND query_id IN (SELECT query_id FROM system.query_log WHERE log_comment='t2_v_1' AND type='QueryFinish') GROUP BY table FORMAT PrettyCompactMonoBlock
```
```
   ┌─table─┬─parts─┬────rows─┐
1. │ src   │     3 │ 3000000 │
2. │ agg   │     3 │ 3000000 │
3. │ agg2  │     3 │ 3000000 │
   └───────┴───────┴─────────┘
```

#### state after (v)#1
```sql
SELECT (SELECT count() FROM bench.src) src_rows, (SELECT sum(v) FROM bench.src) src_sum, (SELECT count() FROM bench.agg) agg_rows, (SELECT sum(s) FROM bench.agg) agg_sum, (SELECT count() FROM bench.agg2) agg2_rows, (SELECT sum(s) FROM bench.agg2) agg2_sum FORMAT PrettyCompactMonoBlock
```
```
   ┌─src_rows─┬─src_sum─┬─agg_rows─┬─agg_sum─┬─agg2_rows─┬─agg2_sum─┐
1. │  3003000 │ 3003000 │  3003000 │ 3005000 │   3003000 │  3005000 │
   └──────────┴─────────┴──────────┴─────────┴───────────┴──────────┘
```

#### T2(v) repeat identical 3M, tok5, #2
```sql
INSERT INTO bench.src SELECT number+10000, 1 FROM numbers(3000000) SETTINGS max_insert_block_size=1000000, max_block_size=1000000, min_insert_block_size_rows=1000000, min_insert_block_size_bytes=0, insert_deduplication_token='tok5', deduplicate_blocks_in_dependent_materialized_views=1, log_comment='t2_v_2'
```
```

```

#### state after (v)#2 (unchanged => whole repeat dropped)
```sql
SELECT (SELECT count() FROM bench.src) src_rows, (SELECT sum(v) FROM bench.src) src_sum, (SELECT count() FROM bench.agg) agg_rows, (SELECT sum(s) FROM bench.agg) agg_sum, (SELECT count() FROM bench.agg2) agg2_rows, (SELECT sum(s) FROM bench.agg2) agg2_sum FORMAT PrettyCompactMonoBlock
```
```
   ┌─src_rows─┬─src_sum─┬─agg_rows─┬─agg_sum─┬─agg2_rows─┬─agg2_sum─┐
1. │  3003000 │ 3003000 │  3003000 │ 3005000 │   3003000 │  3005000 │
   └──────────┴─────────┴──────────┴─────────┴───────────┴──────────┘
```

#### T2 query_log: DuplicatedInsertedBlocks + written rows per insert
```sql
SYSTEM FLUSH LOGS; SELECT log_comment, written_rows, ProfileEvents['DuplicatedInsertedBlocks'] dup_blocks, ProfileEvents['InsertedRows'] ins_rows, query_duration_ms FROM system.query_log WHERE log_comment LIKE 't2_%' AND type='QueryFinish' ORDER BY event_time_microseconds FORMAT PrettyCompactMonoBlock
```
```
   ┌─log_comment─┬─written_rows─┬─dup_blocks─┬─ins_rows─┬─query_duration_ms─┐
1. │ t2_i_1      │         3000 │          0 │     3000 │                 6 │
2. │ t2_i_2      │         3000 │          3 │     3000 │                32 │
3. │ t2_ii_1     │         3000 │          0 │     3000 │                 6 │
4. │ t2_ii_2     │         3000 │          1 │     3000 │                 7 │
5. │ t2_iii      │         3000 │          3 │     3000 │                 7 │
6. │ t2_iv_1     │         3000 │          0 │     3000 │                 7 │
7. │ t2_iv_2     │         3000 │          1 │     3000 │                 6 │
8. │ t2_v_1      │      9000000 │          0 │  9000000 │              1783 │
9. │ t2_v_2      │      9000000 │          9 │  9000000 │              1374 │
   └─────────────┴──────────────┴────────────┴──────────┴───────────────────┘
```

#### T2 part_log: parts per insert per table
```sql
SELECT q.log_comment, p.table, count() parts, sum(p.rows) rows FROM system.part_log p JOIN system.query_log q ON p.query_id=q.query_id WHERE p.database='bench' AND p.event_type='NewPart' AND q.type='QueryFinish' AND q.log_comment LIKE 't2_%' GROUP BY 1,2 ORDER BY 1,2 FORMAT PrettyCompactMonoBlock
```
```
    ┌─log_comment─┬─table─┬─parts─┬────rows─┐
 1. │ t2_i_1      │ agg   │     1 │    1000 │
 2. │ t2_i_1      │ agg2  │     1 │    1000 │
 3. │ t2_i_1      │ src   │     1 │    1000 │
 4. │ t2_ii_1     │ agg   │     1 │    1000 │
 5. │ t2_ii_1     │ agg2  │     1 │    1000 │
 6. │ t2_ii_1     │ src   │     1 │    1000 │
 7. │ t2_ii_2     │ agg   │     1 │    1000 │
 8. │ t2_ii_2     │ agg2  │     1 │    1000 │
 9. │ t2_iv_1     │ agg   │     1 │    1000 │
10. │ t2_iv_1     │ agg2  │     1 │    1000 │
11. │ t2_iv_1     │ src   │     1 │    1000 │
12. │ t2_iv_2     │ agg   │     1 │    1000 │
13. │ t2_iv_2     │ agg2  │     1 │    1000 │
14. │ t2_v_1      │ agg   │     3 │ 3000000 │
15. │ t2_v_1      │ agg2  │     3 │ 3000000 │
16. │ t2_v_1      │ src   │     3 │ 3000000 │
    └─────────────┴───────┴───────┴─────────┘
```

### T2 conclusions (25.3 measured; NOT verified on prod 24.8)
| case | src | agg / agg2 | DuplicatedInsertedBlocks |
|---|---|---|---|
| (i) same bytes + `tok1`, `deduplicate_blocks_in_dependent_materialized_views=1`, twice | 1000 (repeat dropped) | 1000 / 1000 (unchanged — MV chain deduped too) | 3 (src + agg + agg2) |
| (ii) same bytes + `tok2`, `..._materialized_views=0`, twice | 2000 (repeat dropped) | agg +1000 again -> doubled for those keys (agg_sum 3000 for 2000 src rows); agg2 doubled as well | 1 (src only) |
| (iii) DIFFERENT bytes (v=2), same `tok1` | dropped (src still 2000) — the token alone decides, contents ignored | unchanged | 3 |
| (iv) same bytes, NO token, twice (default `..._materialized_views=0`) | 3000 (repeat dropped by block hash) | agg +1000 again (doubled for those keys) — MV chain NOT deduped by hash unless the setting is 1 | 1 (src only) |
| (v) 3,000,000 rows, `max_insert_block_size=1e6`, one token `tok5` | 3 parts (1 M rows each) in src, agg, agg2; repeat dropped ENTIRELY (src 3,003,000 unchanged) | unchanged | 9 = 3 blocks x 3 tables |

Notes: the token is suffixed per block (`tok5` -> 3 distinct block tokens), so a multi-block insert with one user token is fully deduplicated on replay as long as the block split is identical. Without `deduplicate_blocks_in_dependent_materialized_views=1`, a deduplicated source block STILL propagates through the MV chain and double-counts the aggregates — a token/hash dedup on the source table alone is not enough for MV-fed rollups.

#### fill progress
```sql
SELECT elapsed, read_rows, formatReadableSize(read_bytes) rb, written_rows, formatReadableSize(memory_usage) mem, substring(query,13,18) t FROM system.processes WHERE query LIKE 'INSERT%' FORMAT PrettyCompactMonoBlock
```
```
   ┌────elapsed─┬─read_rows─┬─rb────────┬─written_rows─┬─mem────────┬─t──────────────────┐
1. │ 134.261453 │ 161838982 │ 34.52 GiB │     20491350 │ 654.85 MiB │ bench.trades_day S │
   └────────────┴───────────┴───────────┴──────────────┴────────────┴────────────────────┘
```

#### disk
```sql
SELECT formatReadableSize(free_space) FROM system.disks
```
```
17.05 GiB
```

## T3 — Merge engine semantics over two ReplacingMergeTree(ver, is_deleted) members (run during T1 fill)

#### T3 setup
```sql
CREATE TABLE bench.h (m String, k UInt64, d Date, ver UInt64, is_deleted UInt8, x UInt64) ENGINE=ReplacingMergeTree(ver, is_deleted) PARTITION BY toYYYYMM(d) ORDER BY (m, k);
CREATE TABLE bench.c (m String, k UInt64, d Date, ver UInt64, is_deleted UInt8, x UInt64) ENGINE=ReplacingMergeTree(ver, is_deleted) PARTITION BY toYYYYMM(d) ORDER BY (m, k);
INSERT INTO bench.h VALUES ('a',1,'2026-09-10',1,0,10),('a',2,'2026-09-10',1,0,20),('a',3,'2026-09-10',2,1,30),('a',4,'2026-08-15',1,0,40),('b',1,'2026-09-10',1,0,50);
INSERT INTO bench.h VALUES ('a',1,'2026-09-11',3,0,12);
INSERT INTO bench.c VALUES ('a',1,'2026-09-12',2,0,11),('a',2,'2026-09-12',2,1,21),('a',3,'2026-09-12',1,0,31),('a',5,'2026-09-12',1,0,51),('a',4,'2026-08-16',2,1,41);
CREATE TABLE bench.all AS bench.h ENGINE=Merge('bench','^(h|c)$');
```
```

```

#### T3 raw rows in members (no FINAL)
```sql
SELECT _table, * FROM bench.all WHERE m='a' ORDER BY _table, k, ver FORMAT PrettyCompactMonoBlock
```
```
    ┌─_table─┬─m─┬─k─┬──────────d─┬─ver─┬─is_deleted─┬──x─┐
 1. │ c      │ a │ 1 │ 2026-09-12 │   2 │          0 │ 11 │
 2. │ c      │ a │ 2 │ 2026-09-12 │   2 │          1 │ 21 │
 3. │ c      │ a │ 3 │ 2026-09-12 │   1 │          0 │ 31 │
 4. │ c      │ a │ 4 │ 2026-08-16 │   2 │          1 │ 41 │
 5. │ c      │ a │ 5 │ 2026-09-12 │   1 │          0 │ 51 │
 6. │ h      │ a │ 1 │ 2026-09-10 │   1 │          0 │ 10 │
 7. │ h      │ a │ 1 │ 2026-09-11 │   3 │          0 │ 12 │
 8. │ h      │ a │ 2 │ 2026-09-10 │   1 │          0 │ 20 │
 9. │ h      │ a │ 3 │ 2026-09-10 │   2 │          1 │ 30 │
10. │ h      │ a │ 4 │ 2026-08-15 │   1 │          0 │ 40 │
    └────────┴───┴───┴────────────┴─────┴────────────┴────┘
```

#### T3 per-member FINAL (reference)
```sql
SELECT 'h' t, * FROM bench.h FINAL WHERE m='a' UNION ALL SELECT 'c', * FROM bench.c FINAL WHERE m='a' ORDER BY t, k FORMAT PrettyCompactMonoBlock
```
```
Received exception from server (version 25.3.8):
Code: 47. DB::Exception: Received from localhost:9000. DB::Exception: Unknown expression identifier `t` in scope SELECT 'c', * FROM bench.c FINAL WHERE m = 'a' ORDER BY t ASC, k ASC. Maybe you meant: ['d']. (UNKNOWN_IDENTIFIER)
(query: SELECT 'h' t, * FROM bench.h FINAL WHERE m='a' UNION ALL SELECT 'c', * FROM bench.c FINAL WHERE m='a' ORDER BY t, k FORMAT PrettyCompactMonoBlock)
command terminated with exit code 47
(rc=47)
```

#### T3 (a) SELECT * FROM bench.all FINAL WHERE m='a' ORDER BY k
```sql
SELECT _table, * FROM bench.all FINAL WHERE m='a' ORDER BY k, _table FORMAT PrettyCompactMonoBlock
```
```
   ┌─_table─┬─m─┬─k─┬──────────d─┬─ver─┬─is_deleted─┬──x─┐
1. │ c      │ a │ 1 │ 2026-09-12 │   2 │          0 │ 11 │
2. │ h      │ a │ 1 │ 2026-09-11 │   3 │          0 │ 12 │
3. │ h      │ a │ 2 │ 2026-09-10 │   1 │          0 │ 20 │
4. │ c      │ a │ 3 │ 2026-09-12 │   1 │          0 │ 31 │
5. │ h      │ a │ 4 │ 2026-08-15 │   1 │          0 │ 40 │
6. │ c      │ a │ 5 │ 2026-09-12 │   1 │          0 │ 51 │
   └────────┴───┴───┴────────────┴─────┴────────────┴────┘
```

#### T3 (a') FINAL + argMax dedup across members (what an app must do itself)
```sql
SELECT m, k, argMax(x, ver) x, argMax(is_deleted, ver) del, max(ver) ver FROM bench.all FINAL WHERE m='a' GROUP BY m, k ORDER BY k FORMAT PrettyCompactMonoBlock
```
```
Received exception from server (version 25.3.8):
Code: 184. DB::Exception: Received from localhost:9000. DB::Exception: Aggregate function max(ver) AS ver is found inside another aggregate function in query. (ILLEGAL_AGGREGATION)
(query: SELECT m, k, argMax(x, ver) x, argMax(is_deleted, ver) del, max(ver) ver FROM bench.all FINAL WHERE m='a' GROUP BY m, k ORDER BY k FORMAT PrettyCompactMonoBlock)
command terminated with exit code 184
(rc=184)
```

#### T3 (b) EXPLAIN indexes=1 count over Merge with partition+PK predicate
```sql
EXPLAIN indexes=1 SELECT count() FROM bench.all WHERE m='a' AND d >= '2026-09-01'
```
```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      ReadFromMerge
        Expression
          ReadFromMergeTree (bench.c)
          Indexes:
            MinMax
              Keys: 
                d
              Condition: (d in [20697, +Inf))
              Parts: 1/2
              Granules: 1/2
            Partition
              Keys: 
                toYYYYMM(d)
              Condition: (toYYYYMM(d) in [202609, +Inf))
              Parts: 1/1
              Granules: 1/1
            PrimaryKey
              Keys: 
                m
              Condition: (m in [\'a\', \'a\'])
              Parts: 1/1
              Granules: 1/1
        Expression
          ReadFromMergeTree (bench.h)
          Indexes:
            MinMax
              Keys: 
                d
              Condition: (d in [20697, +Inf))
              Parts: 2/3
              Granules: 2/3
            Partition
              Keys: 
                toYYYYMM(d)
              Condition: (toYYYYMM(d) in [202609, +Inf))
              Parts: 2/2
              Granules: 2/2
            PrimaryKey
              Keys: 
                m
              Condition: (m in [\'a\', \'a\'])
              Parts: 2/2
              Granules: 2/2
```

#### T3 (b') EXPLAIN indexes=1 on member bench.h for comparison
```sql
EXPLAIN indexes=1 SELECT count() FROM bench.h WHERE m='a' AND d >= '2026-09-01'
```
```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      Expression
        ReadFromMergeTree (bench.h)
        Indexes:
          MinMax
            Keys: 
              d
            Condition: (d in [20697, +Inf))
            Parts: 2/3
            Granules: 2/3
          Partition
            Keys: 
              toYYYYMM(d)
            Condition: (toYYYYMM(d) in [202609, +Inf))
            Parts: 2/2
            Granules: 2/2
          PrimaryKey
            Keys: 
              m
            Condition: (m in [\'a\', \'a\'])
            Parts: 2/2
            Granules: 2/2
```

#### T3 (c) EXPLAIN PLAN read-in-order over Merge
```sql
EXPLAIN SELECT * FROM bench.all WHERE m='a' ORDER BY k LIMIT 10 SETTINGS optimize_read_in_order=1
```
```
Expression (Project names)
  Limit (preliminary LIMIT (without OFFSET))
    Sorting (Sorting for ORDER BY)
      Expression ((Before ORDER BY + Projection))
        ReadFromMerge
          Expression (( + ( + )))
            Expression
              ReadFromMergeTree (bench.c)
          Expression (( + ( + )))
            Expression
              ReadFromMergeTree (bench.h)
```

#### T3 (c) EXPLAIN PIPELINE read-in-order over Merge
```sql
EXPLAIN PIPELINE SELECT * FROM bench.all WHERE m='a' ORDER BY k LIMIT 10 SETTINGS optimize_read_in_order=1
```
```
(Expression)
ExpressionTransform
  (Limit)
  Limit
    (Sorting)
    MergingSortedTransform 5 → 1
      MergeSortingTransform × 5
        LimitsCheckingTransform × 5
          PartialSortingTransform × 5
            (Expression)
            ExpressionTransform × 5
              (ReadFromMerge)
```

#### T3 (c') EXPLAIN PLAN same query on member bench.h
```sql
EXPLAIN SELECT * FROM bench.h WHERE m='a' ORDER BY k LIMIT 10 SETTINGS optimize_read_in_order=1
```
```
Expression (Project names)
  Limit (preliminary LIMIT (without OFFSET))
    Sorting (Sorting for ORDER BY)
      Expression ((Before ORDER BY + Projection))
        Expression
          ReadFromMergeTree (bench.h)
```

#### T3 (c'') Merge ORDER BY (m,k) matching full PK
```sql
EXPLAIN SELECT * FROM bench.all WHERE m='a' ORDER BY m, k LIMIT 10 SETTINGS optimize_read_in_order=1
```
```
Expression (Project names)
  Limit (preliminary LIMIT (without OFFSET))
    Sorting (Sorting for ORDER BY)
      Expression ((Before ORDER BY + Projection))
        ReadFromMerge
          Expression (( + ( + )))
            Expression
              ReadFromMergeTree (bench.c)
          Expression (( + ( + )))
            Expression
              ReadFromMergeTree (bench.h)
```

## T4 — hash-partition fan-out: parts created by ONE insert block (run during T1 fill)

#### T4 setup + insert %32
```sql
CREATE TABLE bench.hs (mint String, owner String, v UInt64) ENGINE=ReplacingMergeTree(v) PARTITION BY cityHash64(mint)%32 ORDER BY (mint, owner);
CREATE TABLE bench.hs1 (mint String, owner String, v UInt64) ENGINE=ReplacingMergeTree(v) PARTITION BY cityHash64(mint)%1 ORDER BY (mint, owner);
INSERT INTO bench.hs SELECT concat('mint', toString(number%500)) mint, concat('owner', toString(number)) owner, number FROM numbers(2000) SETTINGS max_block_size=2000, max_insert_block_size=2000, log_comment='t4_hs32';
INSERT INTO bench.hs1 SELECT concat('mint', toString(number%500)) mint, concat('owner', toString(number)) owner, number FROM numbers(2000) SETTINGS max_block_size=2000, max_insert_block_size=2000, log_comment='t4_hs1';
```
```

```

#### T4 parts per insert (part_log NewPart by query_id)
```sql
SYSTEM FLUSH LOGS; SELECT q.log_comment, p.table, count() parts, sum(p.rows) rows, uniqExact(p.partition_id) partitions, min(p.rows) min_rows, max(p.rows) max_rows FROM system.part_log p JOIN system.query_log q ON p.query_id=q.query_id WHERE p.database='bench' AND p.table LIKE 'hs%' AND p.event_type='NewPart' AND q.type='QueryFinish' GROUP BY 1,2 ORDER BY 1 FORMAT PrettyCompactMonoBlock
```
```
   ┌─log_comment─┬─table─┬─parts─┬─rows─┬─partitions─┬─min_rows─┬─max_rows─┐
1. │ t4_hs1      │ hs1   │     1 │ 2000 │          1 │     2000 │     2000 │
2. │ t4_hs32     │ hs    │    32 │ 2000 │         32 │       28 │      108 │
   └─────────────┴───────┴───────┴──────┴────────────┴──────────┴──────────┘
```

#### T4 system.parts (active) + distinct mints
```sql
SELECT table, count() parts, sum(rows) rows, uniqExact(partition) partitions FROM system.parts WHERE database='bench' AND table LIKE 'hs%' AND active GROUP BY table FORMAT PrettyCompactMonoBlock; SELECT uniqExact(mint) mints, count() FROM bench.hs
```
```
   ┌─table─┬─parts─┬─rows─┬─partitions─┐
1. │ hs    │    32 │ 2000 │         32 │
2. │ hs1   │     1 │ 2000 │          1 │
   └───────┴───────┴──────┴────────────┘
500	2000
```

## T6 — EXCHANGE TABLES with an attached MV: does the MV follow the NAME or the OBJECT? (run during T1 fill)

#### T6 setup
```sql
CREATE TABLE bench.t1 (k UInt64, v UInt64) ENGINE=MergeTree ORDER BY k;
CREATE TABLE bench.t2 (k UInt64, v UInt64) ENGINE=MergeTree ORDER BY k;
CREATE TABLE bench.tgt (src String, k UInt64, v UInt64) ENGINE=MergeTree ORDER BY k;
CREATE MATERIALIZED VIEW bench.mv1 TO bench.tgt AS SELECT 'via_mv1' src, k, v FROM bench.t1;
INSERT INTO bench.t1 VALUES (1, 100);
```
```

```

#### T6 before exchange: tgt, uuids, dependencies
```sql
SELECT * FROM bench.tgt; SELECT name, uuid, dependencies_table FROM system.tables WHERE database='bench' AND name IN ('t1','t2','mv1') FORMAT PrettyCompactMonoBlock; SHOW CREATE bench.mv1 FORMAT TSVRaw
```
```
via_mv1	1	100
   ┌─name─┬─uuid─────────────────────────────────┬─dependencies_table─┐
1. │ mv1  │ 6dabfe65-6de2-4a04-ab83-376199455bc0 │ []                 │
2. │ t1   │ 60033cc9-0f40-4d78-87b7-a782d9e3fd12 │ ['mv1']            │
3. │ t2   │ 8f03d651-d199-4870-adbe-db2744227567 │ []                 │
   └──────┴──────────────────────────────────────┴────────────────────┘
CREATE MATERIALIZED VIEW bench.mv1 TO bench.tgt
(
    `src` String,
    `k` UInt64,
    `v` UInt64
)
AS SELECT
    'via_mv1' AS src,
    k,
    v
FROM bench.t1
```

#### T6 EXCHANGE TABLES bench.t1 AND bench.t2
```sql
EXCHANGE TABLES bench.t1 AND bench.t2
```
```

```

#### T6 after exchange: uuids, dependencies, MV DDL
```sql
SELECT name, uuid, dependencies_table FROM system.tables WHERE database='bench' AND name IN ('t1','t2','mv1') FORMAT PrettyCompactMonoBlock; SHOW CREATE bench.mv1 FORMAT TSVRaw
```
```
   ┌─name─┬─uuid─────────────────────────────────┬─dependencies_table─┐
1. │ mv1  │ 6dabfe65-6de2-4a04-ab83-376199455bc0 │ []                 │
2. │ t1   │ 8f03d651-d199-4870-adbe-db2744227567 │ ['mv1']            │
3. │ t2   │ 60033cc9-0f40-4d78-87b7-a782d9e3fd12 │ []                 │
   └──────┴──────────────────────────────────────┴────────────────────┘
CREATE MATERIALIZED VIEW bench.mv1 TO bench.tgt
(
    `src` String,
    `k` UInt64,
    `v` UInt64
)
AS SELECT
    'via_mv1' AS src,
    k,
    v
FROM bench.t1
```

#### T6 insert into bench.t1 (NAME t1 = old t2 object) then bench.t2 (old t1 object)
```sql
INSERT INTO bench.t1 VALUES (2, 200); INSERT INTO bench.t2 VALUES (3, 300); SELECT * FROM bench.tgt ORDER BY k FORMAT PrettyCompactMonoBlock; SELECT 't1' n, * FROM bench.t1 UNION ALL SELECT 't2', * FROM bench.t2 ORDER BY n, k FORMAT PrettyCompactMonoBlock
```
```
   ┌─src─────┬─k─┬───v─┐
1. │ via_mv1 │ 1 │ 100 │
2. │ via_mv1 │ 2 │ 200 │
   └─────────┴───┴─────┘
Received exception from server (version 25.3.8):
Code: 47. DB::Exception: Received from localhost:9000. DB::Exception: Unknown expression identifier `n` in scope SELECT 't2', * FROM bench.t2 ORDER BY n ASC, k ASC. Maybe you meant: ['v']. (UNKNOWN_IDENTIFIER)
(query: SELECT 't1' n, * FROM bench.t1 UNION ALL SELECT 't2', * FROM bench.t2 ORDER BY n, k FORMAT PrettyCompactMonoBlock)
command terminated with exit code 47
(rc=47)
```

#### T3 per-member FINAL reference (fixed query)
```sql
SELECT * FROM (SELECT 'h' AS t, * FROM bench.h FINAL WHERE m='a' UNION ALL SELECT 'c' AS t, * FROM bench.c FINAL WHERE m='a') ORDER BY t, k FORMAT PrettyCompactMonoBlock
```
```
   ┌─t─┬─m─┬─k─┬──────────d─┬─ver─┬─is_deleted─┬──x─┐
1. │ c │ a │ 1 │ 2026-09-12 │   2 │          0 │ 11 │
2. │ c │ a │ 3 │ 2026-09-12 │   1 │          0 │ 31 │
3. │ c │ a │ 5 │ 2026-09-12 │   1 │          0 │ 51 │
4. │ h │ a │ 1 │ 2026-09-11 │   3 │          0 │ 12 │
5. │ h │ a │ 2 │ 2026-09-10 │   1 │          0 │ 20 │
6. │ h │ a │ 4 │ 2026-08-15 │   1 │          0 │ 40 │
   └───┴───┴───┴────────────┴─────┴────────────┴────┘
```

#### T3 (a') cross-member dedup the app must do itself (argMax over Merge FINAL)
```sql
SELECT m, k, argMax(x, ver) AS x_latest, argMax(is_deleted, ver) AS del_latest, max(ver) AS ver_max FROM bench.all FINAL WHERE m='a' GROUP BY m, k ORDER BY k FORMAT PrettyCompactMonoBlock
```
```
   ┌─m─┬─k─┬─x_latest─┬─del_latest─┬─ver_max─┐
1. │ a │ 1 │       12 │          0 │       3 │
2. │ a │ 2 │       20 │          0 │       1 │
3. │ a │ 3 │       31 │          0 │       1 │
4. │ a │ 4 │       40 │          0 │       1 │
5. │ a │ 5 │       51 │          0 │       1 │
   └───┴───┴──────────┴────────────┴─────────┘
```

#### T3 (c) EXPLAIN actions=1 over Merge (look for ReadType)
```sql
EXPLAIN actions=1 SELECT * FROM bench.all WHERE m='a' ORDER BY k LIMIT 10 SETTINGS optimize_read_in_order=1
```
```
Expression (Project names)
Actions: INPUT : 0 -> __table1.m String : 0
         INPUT : 1 -> __table1.k UInt64 : 1
         INPUT : 2 -> __table1.d Date : 2
         INPUT : 3 -> __table1.ver UInt64 : 3
         INPUT : 4 -> __table1.is_deleted UInt8 : 4
         INPUT : 5 -> __table1.x UInt64 : 5
         ALIAS __table1.m :: 0 -> m String : 6
         ALIAS __table1.k :: 1 -> k UInt64 : 0
         ALIAS __table1.d :: 2 -> d Date : 1
         ALIAS __table1.ver :: 3 -> ver UInt64 : 2
         ALIAS __table1.is_deleted :: 4 -> is_deleted UInt8 : 3
         ALIAS __table1.x :: 5 -> x UInt64 : 4
Positions: 6 0 1 2 3 4
  Limit (preliminary LIMIT (without OFFSET))
  Limit 10
  Offset 0
    Sorting (Sorting for ORDER BY)
    Sort description: __table1.k ASC
    Limit 10
      Expression ((Before ORDER BY + Projection))
      Actions: INPUT :: 0 -> __table1.m String : 0
               INPUT :: 1 -> __table1.k UInt64 : 1
               INPUT :: 2 -> __table1.d Date : 2
               INPUT :: 3 -> __table1.ver UInt64 : 3
               INPUT :: 4 -> __table1.is_deleted UInt8 : 4
               INPUT :: 5 -> __table1.x UInt64 : 5
      Positions: 1 0 2 3 4 5
        ReadFromMerge
          Expression (( + ( + )))
          Actions: INPUT : 1 -> k UInt64 : 0
                   INPUT : 2 -> d Date : 1
                   INPUT : 3 -> ver UInt64 : 2
                   INPUT : 4 -> is_deleted UInt8 : 3
                   INPUT : 5 -> x UInt64 : 4
                   INPUT : 0 -> materialize(m) String : 5
                   FUNCTION materialize(k :: 0) -> materialize(k) UInt64 : 6
                   FUNCTION materialize(d :: 1) -> materialize(d) Date : 0
                   FUNCTION materialize(ver :: 2) -> materialize(ver) UInt64 : 1
                   FUNCTION materialize(is_deleted :: 3) -> materialize(is_deleted) UInt8 : 2
                   FUNCTION materialize(x :: 4) -> materialize(x) UInt64 : 3
                   ALIAS materialize(m) :: 5 -> m String : 4
                   ALIAS materialize(k) :: 6 -> k UInt64 : 5
                   ALIAS materialize(d) :: 0 -> d Date : 6
                   ALIAS materialize(ver) :: 1 -> ver UInt64 : 0
                   ALIAS materialize(is_deleted) :: 2 -> is_deleted UInt8 : 1
                   ALIAS materialize(x) :: 3 -> x UInt64 : 2
                   ALIAS m :: 4 -> __table1.m String : 3
                   ALIAS k :: 5 -> __table1.k UInt64 : 4
                   ALIAS d :: 6 -> __table1.d Date : 5
                   ALIAS ver :: 0 -> __table1.ver UInt64 : 6
                   ALIAS is_deleted :: 1 -> __table1.is_deleted UInt8 : 0
                   ALIAS x :: 2 -> __table1.x UInt64 : 1
          Positions: 3 4 5 6 0 1
            Expression
            Actions: INPUT :: 0 -> materialize(m) String : 0
                     INPUT :: 1 -> m String : 1
            Positions: 0
              ReadFromMergeTree (bench.c)
              ReadType: Default
              Parts: 2
              Granules: 2
              Prewhere info
              Need filter: 1
                Prewhere filter
                Prewhere filter column: equals(__table1.m, \'a\'_String) (removed)
                Actions: INPUT : 0 -> m String : 0
                         COLUMN Const(String) -> \'a\'_String String : 1
                         FUNCTION materialize(m : 0) -> materialize(m) String : 2
                         FUNCTION equals(materialize(m) : 2, \'a\'_String :: 1) -> equals(__table1.m, \'a\'_String) UInt8 : 3
                Positions: 2 0 3
          Expression (( + ( + )))
          Actions: INPUT : 1 -> k UInt64 : 0
                   INPUT : 2 -> d Date : 1
                   INPUT : 3 -> ver UInt64 : 2
                   INPUT : 4 -> is_deleted UInt8 : 3
                   INPUT : 5 -> x UInt64 : 4
                   INPUT : 0 -> materialize(m) String : 5
                   FUNCTION materialize(k :: 0) -> materialize(k) UInt64 : 6
                   FUNCTION materialize(d :: 1) -> materialize(d) Date : 0
                   FUNCTION materialize(ver :: 2) -> materialize(ver) UInt64 : 1
                   FUNCTION materialize(is_deleted :: 3) -> materialize(is_deleted) UInt8 : 2
                   FUNCTION materialize(x :: 4) -> materialize(x) UInt64 : 3
                   ALIAS materialize(m) :: 5 -> m String : 4
                   ALIAS materialize(k) :: 6 -> k UInt64 : 5
                   ALIAS materialize(d) :: 0 -> d Date : 6
                   ALIAS materialize(ver) :: 1 -> ver UInt64 : 0
                   ALIAS materialize(is_deleted) :: 2 -> is_deleted UInt8 : 1
                   ALIAS materialize(x) :: 3 -> x UInt64 : 2
                   ALIAS m :: 4 -> __table1.m String : 3
                   ALIAS k :: 5 -> __table1.k UInt64 : 4
                   ALIAS d :: 6 -> __table1.d Date : 5
                   ALIAS ver :: 0 -> __table1.ver UInt64 : 6
                   ALIAS is_deleted :: 1 -> __table1.is_deleted UInt8 : 0
                   ALIAS x :: 2 -> __table1.x UInt64 : 1
          Positions: 3 4 5 6 0 1
            Expression
            Actions: INPUT :: 0 -> materialize(m) String : 0
                     INPUT :: 1 -> m String : 1
            Positions: 0
              ReadFromMergeTree (bench.h)
              ReadType: Default
              Parts: 3
              Granules: 3
              Prewhere info
              Need filter: 1
                Prewhere filter
                Prewhere filter column: equals(__table1.m, \'a\'_String) (removed)
                Actions: INPUT : 0 -> m String : 0
                         COLUMN Const(String) -> \'a\'_String String : 1
                         FUNCTION materialize(m : 0) -> materialize(m) String : 2
                         FUNCTION equals(materialize(m) : 2, \'a\'_String :: 1) -> equals(__table1.m, \'a\'_String) UInt8 : 3
                Positions: 2 0 3
```

#### T3 (c') EXPLAIN actions=1 on member bench.h (look for ReadType: InOrder)
```sql
EXPLAIN actions=1 SELECT * FROM bench.h WHERE m='a' ORDER BY k LIMIT 10 SETTINGS optimize_read_in_order=1
```
```
Expression (Project names)
Actions: INPUT : 0 -> __table1.m String : 0
         INPUT : 1 -> __table1.k UInt64 : 1
         INPUT : 2 -> __table1.d Date : 2
         INPUT : 3 -> __table1.ver UInt64 : 3
         INPUT : 4 -> __table1.is_deleted UInt8 : 4
         INPUT : 5 -> __table1.x UInt64 : 5
         ALIAS __table1.m :: 0 -> m String : 6
         ALIAS __table1.k :: 1 -> k UInt64 : 0
         ALIAS __table1.d :: 2 -> d Date : 1
         ALIAS __table1.ver :: 3 -> ver UInt64 : 2
         ALIAS __table1.is_deleted :: 4 -> is_deleted UInt8 : 3
         ALIAS __table1.x :: 5 -> x UInt64 : 4
Positions: 6 0 1 2 3 4
  Limit (preliminary LIMIT (without OFFSET))
  Limit 10
  Offset 0
    Sorting (Sorting for ORDER BY)
    Prefix sort description: __table1.k ASC
    Result sort description: __table1.k ASC
    Limit 10
      Expression ((Before ORDER BY + Projection))
      Actions: INPUT :: 0 -> __table1.m String : 0
               INPUT :: 1 -> __table1.k UInt64 : 1
               INPUT :: 2 -> __table1.d Date : 2
               INPUT :: 3 -> __table1.ver UInt64 : 3
               INPUT :: 4 -> __table1.is_deleted UInt8 : 4
               INPUT :: 5 -> __table1.x UInt64 : 5
      Positions: 1 0 2 3 4 5
        Expression
        Actions: INPUT : 1 -> k UInt64 : 0
                 INPUT : 2 -> d Date : 1
                 INPUT : 3 -> ver UInt64 : 2
                 INPUT : 4 -> is_deleted UInt8 : 3
                 INPUT : 5 -> x UInt64 : 4
                 INPUT : 0 -> m String : 5
                 ALIAS k :: 0 -> __table1.k UInt64 : 6
                 ALIAS d :: 1 -> __table1.d Date : 0
                 ALIAS ver :: 2 -> __table1.ver UInt64 : 1
                 ALIAS is_deleted :: 3 -> __table1.is_deleted UInt8 : 2
                 ALIAS x :: 4 -> __table1.x UInt64 : 3
                 ALIAS m :: 5 -> __table1.m String : 4
        Positions: 4 6 0 1 2 3
          ReadFromMergeTree (bench.h)
          ReadType: InOrder
          Parts: 3
          Granules: 3
          Prewhere info
          Need filter: 1
            Prewhere filter
            Prewhere filter column: equals(__table1.m, \'a\'_String) (removed)
            Actions: INPUT : 0 -> m String : 0
                     COLUMN Const(String) -> \'a\'_String String : 1
                     FUNCTION equals(m : 0, \'a\'_String :: 1) -> equals(__table1.m, \'a\'_String) UInt8 : 2
            Positions: 0 2
```

#### T3 (c') EXPLAIN PIPELINE on member bench.h
```sql
EXPLAIN PIPELINE SELECT * FROM bench.h WHERE m='a' ORDER BY k LIMIT 10 SETTINGS optimize_read_in_order=1
```
```
(Expression)
ExpressionTransform
  (Limit)
  Limit
    (Sorting)
    MergingSortedTransform 3 → 1
      BufferChunks × 3
        (Expression)
        ExpressionTransform × 3
          (Expression)
          ExpressionTransform × 3
            (ReadFromMergeTree)
            MergeTreeSelect(pool: ReadPoolInOrder, algorithm: InOrder) × 3 0 → 1
```

#### T3 (c) query_log check: rows read by ORDER BY k LIMIT 1 over Merge vs member (read-in-order would stop early)
```sql
SELECT * FROM bench.all WHERE m='a' ORDER BY k LIMIT 1 SETTINGS optimize_read_in_order=1, log_comment='t3_rio_merge' FORMAT Null; SELECT * FROM bench.h WHERE m='a' ORDER BY k LIMIT 1 SETTINGS optimize_read_in_order=1, log_comment='t3_rio_member' FORMAT Null; SYSTEM FLUSH LOGS; SELECT log_comment, read_rows, ProfileEvents['SelectedParts'] parts, ProfileEvents['SelectedMarks'] marks FROM system.query_log WHERE type='QueryFinish' AND log_comment LIKE 't3_rio_%' ORDER BY event_time_microseconds FORMAT PrettyCompactMonoBlock
```
```
   ┌─log_comment───┬─read_rows─┬─parts─┬─marks─┐
1. │ t3_rio_merge  │        11 │     5 │     5 │
2. │ t3_rio_member │         6 │     3 │     3 │
   └───────────────┴───────────┴───────┴───────┘
```

#### T6 member contents after the two inserts (fixed query)
```sql
SELECT * FROM (SELECT 't1' AS n, * FROM bench.t1 UNION ALL SELECT 't2' AS n, * FROM bench.t2) ORDER BY n, k FORMAT PrettyCompactMonoBlock; SELECT * FROM bench.tgt ORDER BY k FORMAT PrettyCompactMonoBlock
```
```
   ┌─n──┬─k─┬───v─┐
1. │ t1 │ 2 │ 200 │
2. │ t2 │ 1 │ 100 │
3. │ t2 │ 3 │ 300 │
   └────┴───┴─────┘
   ┌─src─────┬─k─┬───v─┐
1. │ via_mv1 │ 1 │ 100 │
2. │ via_mv1 │ 2 │ 200 │
   └─────────┴───┴─────┘
```

#### fill progress
```sql
SELECT elapsed, read_rows, written_rows, formatReadableSize(memory_usage) mem, substring(query,13,18) t FROM system.processes WHERE query LIKE 'INSERT%' FORMAT PrettyCompactMonoBlock; SELECT formatReadableSize(free_space) free FROM system.disks
```
```
   ┌────elapsed─┬─read_rows─┬─written_rows─┬─mem────────┬─t──────────────────┐
1. │ 261.231045 │ 254085410 │     32620928 │ 689.72 MiB │ bench.trades_day S │
   └────────────┴───────────┴──────────────┴────────────┴────────────────────┘
19.86 GiB
```

### T3 conclusions (25.3 measured)
- (a) `SELECT ... FROM bench.all FINAL` is ACCEPTED on a `Merge` table and FINAL is applied **per member**: inside `h`, k=1 collapsed to ver 3 and the `is_deleted=1` row k=3 vanished; inside `c`, k=2 (is_deleted=1) vanished. It does **NOT** dedup across members: k=1 is returned twice (c ver 2 x=11 and h ver 3 x=12), h's k=2 ver 1 survives although c holds a newer is_deleted=1 for it, and h's k=4 survives although c holds a newer deleted version. Cross-member dedup must be done by the reader (`GROUP BY m,k` + `argMax(..., ver)`), see (a'), which also has to apply the `is_deleted` flag itself (k=2 and k=4 still come back with del_latest=0 there because per-member FINAL had already removed the deleted row before argMax saw it — i.e. the `is_deleted` semantics are silently lost across members).
- (b) `EXPLAIN indexes=1` shows a separate `ReadFromMergeTree (bench.c)` / `(bench.h)` node under `ReadFromMerge`, each with MinMax + Partition (`toYYYYMM(d) in [202609,+Inf)`, Parts 1/2 in c) + PrimaryKey (`m in ['a','a']`) pruning — pruning IS applied inside each member exactly as on the member alone.
- (c) read-in-order is **NOT** used through `Merge` in 25.3: `EXPLAIN actions=1` shows `ReadType: Default` for both members under `ReadFromMerge` and a full `MergeSortingTransform x 5` in the pipeline, whereas the identical query on `bench.h` shows `ReadType: InOrder`, `MergeTreeSelect(pool: ReadPoolInOrder, algorithm: InOrder)` and "Prefix sort description". Ordering by the full key `(m,k)` does not change this. `LIMIT 1` read 11 rows / 5 parts through Merge (everything) vs 6 rows / 3 parts on the member. A hot/cold split behind a Merge table therefore loses the tape-read (ORDER BY slot DESC LIMIT n) early-exit; the reader must query the members separately (UNION ALL) to keep read-in-order.

### T4 conclusions (25.3 measured)
- ONE insert block of 2,000 rows over 500 distinct mints into `PARTITION BY cityHash64(mint)%32` produced **32 parts** (one per partition, 28..108 rows each) — `system.part_log` NewPart count for the query_id = 32, `system.parts` active = 32. The `%1` control produced **1 part**. Hash partitioning multiplies parts-per-insert by the number of partitions touched (with real mint cardinality per flush, that is all 32 every time).

### T6 conclusions (25.3 measured)
- Before EXCHANGE: `t1` uuid 60033cc9..., `dependencies_table ['mv1']`. After `EXCHANGE TABLES bench.t1 AND bench.t2`: the NAME `t1` now has uuid 8f03d651... (the old t2 object) and it is the one carrying `dependencies_table ['mv1']`; `SHOW CREATE bench.mv1` still says `FROM bench.t1`.
- INSERT into `bench.t1` (old t2 object) -> MV fired (tgt got k=2). INSERT into `bench.t2` (old t1 object, the one the MV was created on) -> MV did NOT fire (k=3 absent from tgt). **The MV follows the table NAME, not the object.** EXCHANGE is therefore safe for a "build-then-swap" of an MV source table: the MV keeps feeding from whatever is called `bench.t1`.

## T5 — partition operations

#### T5(a) MV on bench.h + REPLACE PARTITION 202609 FROM bench.c
```sql
CREATE TABLE bench.h_cnt (c UInt64, t DateTime DEFAULT now()) ENGINE=MergeTree ORDER BY t;
CREATE MATERIALIZED VIEW bench.mv_h_cnt TO bench.h_cnt AS SELECT count() AS c FROM bench.h;
INSERT INTO bench.h VALUES ('z',9,'2026-09-30',1,0,1);
SELECT 'h_cnt rows after a normal insert (MV works):', count() FROM bench.h_cnt;
SELECT 'h rows in 202609 before REPLACE:', count() FROM bench.h WHERE toYYYYMM(d)=202609;
ALTER TABLE bench.h REPLACE PARTITION 202609 FROM bench.c;
SELECT 'h rows in 202609 after REPLACE:', count() FROM bench.h WHERE toYYYYMM(d)=202609;
SELECT 'c rows in 202609 after REPLACE (source untouched?):', count() FROM bench.c WHERE toYYYYMM(d)=202609;
SELECT 'h_cnt rows after REPLACE PARTITION (unchanged => MV did NOT fire):', count() FROM bench.h_cnt;
SYSTEM FLUSH LOGS;
SELECT event_type, table, partition_id, rows FROM system.part_log WHERE database='bench' AND table IN ('h','h_cnt') AND event_time > now()-120 ORDER BY event_time_microseconds FORMAT PrettyCompactMonoBlock;
```
```
h_cnt rows after a normal insert (MV works):	1
h rows in 202609 before REPLACE:	6
h rows in 202609 after REPLACE:	4
c rows in 202609 after REPLACE (source untouched?):	4
h_cnt rows after REPLACE PARTITION (unchanged => MV did NOT fire):	1
   ┌─event_type─┬─table─┬─partition_id─┬─rows─┐
1. │ NewPart    │ h     │ 202609       │    1 │
2. │ NewPart    │ h_cnt │ all          │    1 │
3. │ NewPart    │ h     │ 202609       │    4 │
   └────────────┴───────┴──────────────┴──────┘
```

T5(b) ATTACH PARTITION FROM between tables with different storage policies: SKIPPED — this server has exactly one storage policy ('default', volume 'default', disk 'default'), so the cross-policy error text cannot be produced here.

#### T5(c) setup: force-merge-by-age table + control
```sql
CREATE TABLE bench.agemerge (p UInt8, k UInt64) ENGINE=MergeTree PARTITION BY p ORDER BY k SETTINGS min_age_to_force_merge_seconds=60, min_age_to_force_merge_on_partition_only=1;
CREATE TABLE bench.agemerge_ctl (p UInt8, k UInt64) ENGINE=MergeTree PARTITION BY p ORDER BY k;
```
```

```

T5(c) 20 single-row inserts into closed partition p=1 of both tables done at 2026-09-30T14:57:46Z (T0). Open partition p=2 receives one insert every 15 s during the wait.

#### INSERT bench.trades_day
```sql
INSERT INTO bench.trades_day SELECT * FROM pulse.trades WHERE toYYYYMMDD(block_time) BETWEEN 20260907 AND 20260925 AND cityHash64(mint)%8=0 SETTINGS max_threads=2, max_insert_threads=2, max_memory_usage=5000000000, max_execution_time=0, log_comment='t1_fill_day'
```
```

```

T1 fill bench.trades_day finished 2026-09-30T14:57:48Z

#### T5(c) parts at T0+0s
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge_ctl │ 1         │     1 │   20 │
   └──────────────┴───────────┴───────┴──────┘
```

#### disk after fill day
```sql
SELECT formatReadableSize(free_space) free FROM system.disks
```
```
21.58 GiB
```

T1 fill bench.trades_month started 2026-09-30T14:57:50Z

#### T5(c) parts at T0+19s (after open-partition insert #1)
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge     │ 2         │     1 │    1 │
3. │ agemerge_ctl │ 1         │     1 │   20 │
4. │ agemerge_ctl │ 2         │     1 │    1 │
   └──────────────┴───────────┴───────┴──────┘
```

#### T5(c) parts at T0+37s (after open-partition insert #2)
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge     │ 2         │     2 │    2 │
3. │ agemerge_ctl │ 1         │     1 │   20 │
4. │ agemerge_ctl │ 2         │     2 │    2 │
   └──────────────┴───────────┴───────┴──────┘
```

#### T5(c) parts at T0+56s (after open-partition insert #3)
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge     │ 2         │     3 │    3 │
3. │ agemerge_ctl │ 1         │     1 │   20 │
4. │ agemerge_ctl │ 2         │     3 │    3 │
   └──────────────┴───────────┴───────┴──────┘
```

#### T5(c) parts at T0+75s (after open-partition insert #4)
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge     │ 2         │     4 │    4 │
3. │ agemerge_ctl │ 1         │     1 │   20 │
4. │ agemerge_ctl │ 2         │     4 │    4 │
   └──────────────┴───────────┴───────┴──────┘
```

#### T5(c) parts at T0+93s (after open-partition insert #5)
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge     │ 2         │     1 │    5 │
3. │ agemerge_ctl │ 1         │     1 │   20 │
4. │ agemerge_ctl │ 2         │     1 │    5 │
   └──────────────┴───────────┴───────┴──────┘
```

#### T5(c) parts at T0+112s (after open-partition insert #6)
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge     │ 2         │     2 │    6 │
3. │ agemerge_ctl │ 1         │     1 │   20 │
4. │ agemerge_ctl │ 2         │     2 │    6 │
   └──────────────┴───────────┴───────┴──────┘
```

#### T5(c) parts at T0+131s (after open-partition insert #7)
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge     │ 2         │     3 │    7 │
3. │ agemerge_ctl │ 1         │     1 │   20 │
4. │ agemerge_ctl │ 2         │     3 │    7 │
   └──────────────┴───────────┴───────┴──────┘
```

#### T5(c) parts at T0+149s (after open-partition insert #8)
```sql
SELECT table, partition, count() parts, sum(rows) rows FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┐
1. │ agemerge     │ 1         │     1 │   20 │
2. │ agemerge     │ 2         │     4 │    8 │
3. │ agemerge_ctl │ 1         │     1 │   20 │
4. │ agemerge_ctl │ 2         │     4 │    8 │
   └──────────────┴───────────┴───────┴──────┘
```

#### T5(c) merges executed on agemerge tables (part_log MergeParts)
```sql
SYSTEM FLUSH LOGS; SELECT table, partition_id, event_time, rows, merge_reason, length(merged_from) n_src FROM system.part_log WHERE database='bench' AND table LIKE 'agemerge%' AND event_type='MergeParts' ORDER BY event_time_microseconds FORMAT PrettyCompactMonoBlock
```
```
    ┌─table────────┬─partition_id─┬──────────event_time─┬─rows─┬─merge_reason─┬─n_src─┐
 1. │ agemerge     │ 1            │ 2026-09-30 14:57:19 │    5 │ RegularMerge │     5 │
 2. │ agemerge_ctl │ 1            │ 2026-09-30 14:57:20 │    5 │ RegularMerge │     5 │
 3. │ agemerge     │ 1            │ 2026-09-30 14:57:28 │   10 │ RegularMerge │     6 │
 4. │ agemerge_ctl │ 1            │ 2026-09-30 14:57:28 │   10 │ RegularMerge │     6 │
 5. │ agemerge     │ 1            │ 2026-09-30 14:57:37 │   15 │ RegularMerge │     6 │
 6. │ agemerge_ctl │ 1            │ 2026-09-30 14:57:37 │   15 │ RegularMerge │     6 │
 7. │ agemerge     │ 1            │ 2026-09-30 14:57:46 │   20 │ RegularMerge │     6 │
 8. │ agemerge_ctl │ 1            │ 2026-09-30 14:57:46 │   20 │ RegularMerge │     6 │
 9. │ agemerge     │ 2            │ 2026-09-30 14:59:19 │    5 │ RegularMerge │     5 │
10. │ agemerge_ctl │ 2            │ 2026-09-30 14:59:19 │    5 │ RegularMerge │     5 │
    └──────────────┴──────────────┴─────────────────────┴──────┴──────────────┴───────┘
```

#### INSERT bench.trades_month
```sql
INSERT INTO bench.trades_month SELECT * FROM pulse.trades WHERE toYYYYMMDD(block_time) BETWEEN 20260907 AND 20260925 AND cityHash64(mint)%8=0 SETTINGS max_threads=2, max_insert_threads=2, max_memory_usage=5000000000, max_execution_time=0, log_comment='t1_fill_month'
```
```

```

T1 fill bench.trades_month finished 2026-09-30T15:01:41Z

#### disk after fill month
```sql
SELECT formatReadableSize(free_space) free FROM system.disks
```
```
12.14 GiB
```

#### parts per partition BEFORE OPTIMIZE
```sql
SELECT table, partition, count() parts, sum(rows) rows, formatReadableSize(sum(bytes_on_disk)) disk, sum(marks) marks FROM system.parts WHERE database='bench' AND table LIKE 'trades_%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
    ┌─table────────┬─partition─┬─parts─┬─────rows─┬─disk───────┬─marks─┐
 1. │ trades_day   │ 20260907  │     2 │   768009 │ 74.06 MiB  │    97 │
 2. │ trades_day   │ 20260908  │     5 │  1977889 │ 194.79 MiB │   249 │
 3. │ trades_day   │ 20260909  │     8 │  2000498 │ 192.41 MiB │   257 │
 4. │ trades_day   │ 20260910  │     7 │  2517651 │ 239.08 MiB │   318 │
 5. │ trades_day   │ 20260911  │     2 │  2369520 │ 220.75 MiB │   294 │
 6. │ trades_day   │ 20260912  │     7 │  2177364 │ 208.44 MiB │   276 │
 7. │ trades_day   │ 20260913  │     2 │  2542976 │ 240.21 MiB │   315 │
 8. │ trades_day   │ 20260914  │     2 │  2371939 │ 224.28 MiB │   300 │
 9. │ trades_day   │ 20260915  │     6 │  2266756 │ 215.64 MiB │   285 │
10. │ trades_day   │ 20260916  │     8 │  2118509 │ 208.75 MiB │   270 │
11. │ trades_day   │ 20260917  │     5 │  1190615 │ 115.80 MiB │   153 │
12. │ trades_day   │ 20260918  │     2 │   665428 │ 76.61 MiB  │    84 │
13. │ trades_day   │ 20260919  │     7 │  2896889 │ 315.41 MiB │   364 │
14. │ trades_day   │ 20260920  │     3 │  3124003 │ 334.85 MiB │   389 │
15. │ trades_day   │ 20260921  │     6 │  2224450 │ 229.94 MiB │   281 │
16. │ trades_day   │ 20260922  │     2 │  2671751 │ 287.83 MiB │   331 │
17. │ trades_day   │ 20260923  │     2 │  2521231 │ 262.64 MiB │   312 │
18. │ trades_day   │ 20260924  │     8 │  2536770 │ 283.25 MiB │   322 │
19. │ trades_day   │ 20260925  │     2 │  1125356 │ 123.15 MiB │   141 │
20. │ trades_month │ 202609    │    11 │ 40066743 │ 3.95 GiB   │  4921 │
    └──────────────┴───────────┴───────┴──────────┴────────────┴───────┘
```

#### table totals BEFORE OPTIMIZE
```sql
SELECT table, count() parts, sum(rows) rows, formatReadableSize(sum(bytes_on_disk)) disk, formatReadableSize(sum(data_compressed_bytes)) data_c, formatReadableSize(sum(data_uncompressed_bytes)) data_u, sum(marks) marks FROM system.parts WHERE database='bench' AND table LIKE 'trades_%' AND active GROUP BY table FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─parts─┬─────rows─┬─disk─────┬─data_c───┬─data_u────┬─marks─┐
1. │ trades_month │    11 │ 40066743 │ 3.95 GiB │ 3.94 GiB │ 12.04 GiB │  4921 │
2. │ trades_day   │    86 │ 40067604 │ 3.95 GiB │ 3.94 GiB │ 11.88 GiB │  5038 │
   └──────────────┴───────┴──────────┴──────────┴──────────┴───────────┴───────┘
```

T5(c) first attempt was INCONCLUSIVE: the 20 inserts took ~45 s (one kubectl exec each) and the regular selector had already merged the closed partition to 1 part (in 5/6-part steps, merge_reason=RegularMerge) before T0; the open partition also collapsed to 1 part at T0+93s by a regular merge. Second attempt below: SYSTEM STOP MERGES on both tables first, create 20 parts, let them age > 60 s, then START MERGES and watch part_log merged_from sizes (a single 20-way merge = age-forced; 5/6-way steps = regular selector).

#### T5(c2) setup
```sql
DROP TABLE bench.agemerge; DROP TABLE bench.agemerge_ctl;
CREATE TABLE bench.agemerge (p UInt8, k UInt64) ENGINE=MergeTree PARTITION BY p ORDER BY k SETTINGS min_age_to_force_merge_seconds=60, min_age_to_force_merge_on_partition_only=1;
CREATE TABLE bench.agemerge_ctl (p UInt8, k UInt64) ENGINE=MergeTree PARTITION BY p ORDER BY k;
SYSTEM STOP MERGES bench.agemerge; SYSTEM STOP MERGES bench.agemerge_ctl;
```
```

```

#### T5(c2) parts at T0 (merges stopped) 2026-09-30T15:02:24Z
```sql
SELECT table, partition, count() parts, sum(rows) rows, min(modification_time) oldest, max(modification_time) newest FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┬──────────────oldest─┬──────────────newest─┐
1. │ agemerge     │ 1         │    20 │   20 │ 2026-09-30 15:01:51 │ 2026-09-30 15:02:24 │
2. │ agemerge_ctl │ 1         │    20 │   20 │ 2026-09-30 15:01:51 │ 2026-09-30 15:02:24 │
   └──────────────┴───────────┴───────┴──────┴─────────────────────┴─────────────────────┘
```

#### T5(c2) parts at T0+74s just before START MERGES (closed p=1 parts are > 60 s old; open p=2 parts ~25 s old)
```sql
SELECT table, partition, count() parts, sum(rows) rows, min(modification_time) oldest, max(modification_time) newest FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┬──────────────oldest─┬──────────────newest─┐
1. │ agemerge     │ 1         │    20 │   20 │ 2026-09-30 15:01:51 │ 2026-09-30 15:02:24 │
2. │ agemerge     │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
3. │ agemerge_ctl │ 1         │    20 │   20 │ 2026-09-30 15:01:51 │ 2026-09-30 15:02:24 │
4. │ agemerge_ctl │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
   └──────────────┴───────────┴───────┴──────┴─────────────────────┴─────────────────────┘
```

#### T5(c2) START MERGES 2026-09-30T15:03:40Z
```sql
SYSTEM START MERGES bench.agemerge; SYSTEM START MERGES bench.agemerge_ctl
```
```

```

#### T5(c2) parts at +81s
```sql
SELECT table, partition, count() parts, sum(rows) rows, min(modification_time) oldest, max(modification_time) newest FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┬──────────────oldest─┬──────────────newest─┐
1. │ agemerge     │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
2. │ agemerge     │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
3. │ agemerge_ctl │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
4. │ agemerge_ctl │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
   └──────────────┴───────────┴───────┴──────┴─────────────────────┴─────────────────────┘
```

#### T5(c2) parts at +88s
```sql
SELECT table, partition, count() parts, sum(rows) rows, min(modification_time) oldest, max(modification_time) newest FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┬──────────────oldest─┬──────────────newest─┐
1. │ agemerge     │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
2. │ agemerge     │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
3. │ agemerge_ctl │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
4. │ agemerge_ctl │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
   └──────────────┴───────────┴───────┴──────┴─────────────────────┴─────────────────────┘
```

#### T5(c2) parts at +102s
```sql
SELECT table, partition, count() parts, sum(rows) rows, min(modification_time) oldest, max(modification_time) newest FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┬──────────────oldest─┬──────────────newest─┐
1. │ agemerge     │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
2. │ agemerge     │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
3. │ agemerge_ctl │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
4. │ agemerge_ctl │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
   └──────────────┴───────────┴───────┴──────┴─────────────────────┴─────────────────────┘
```

#### T5(c2) parts at +124s
```sql
SELECT table, partition, count() parts, sum(rows) rows, min(modification_time) oldest, max(modification_time) newest FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┬──────────────oldest─┬──────────────newest─┐
1. │ agemerge     │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
2. │ agemerge     │ 2         │     1 │    2 │ 2026-09-30 15:04:17 │ 2026-09-30 15:04:17 │
3. │ agemerge_ctl │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
4. │ agemerge_ctl │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
   └──────────────┴───────────┴───────┴──────┴─────────────────────┴─────────────────────┘
```

#### T5(c2) parts at +166s
```sql
SELECT table, partition, count() parts, sum(rows) rows, min(modification_time) oldest, max(modification_time) newest FROM system.parts WHERE database='bench' AND table LIKE 'agemerge%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition─┬─parts─┬─rows─┬──────────────oldest─┬──────────────newest─┐
1. │ agemerge     │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
2. │ agemerge     │ 2         │     1 │    2 │ 2026-09-30 15:04:17 │ 2026-09-30 15:04:17 │
3. │ agemerge_ctl │ 1         │     1 │   20 │ 2026-09-30 15:03:42 │ 2026-09-30 15:03:42 │
4. │ agemerge_ctl │ 2         │     2 │    2 │ 2026-09-30 15:03:13 │ 2026-09-30 15:03:13 │
   └──────────────┴───────────┴───────┴──────┴─────────────────────┴─────────────────────┘
```

#### T5(c2) merges (part_log MergeParts, merged_from sizes)
```sql
SYSTEM FLUSH LOGS; SELECT table, partition_id, event_time, rows, merge_reason, length(merged_from) n_src FROM system.part_log WHERE database='bench' AND table LIKE 'agemerge%' AND event_type='MergeParts' AND event_time >= toDateTime(1790780544) ORDER BY event_time_microseconds FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─partition_id─┬──────────event_time─┬─rows─┬─merge_reason─┬─n_src─┐
1. │ agemerge     │ 1            │ 2026-09-30 15:03:42 │   20 │ RegularMerge │    20 │
2. │ agemerge_ctl │ 1            │ 2026-09-30 15:03:42 │   20 │ RegularMerge │    20 │
3. │ agemerge     │ 2            │ 2026-09-30 15:04:17 │    2 │ RegularMerge │     2 │
   └──────────────┴──────────────┴─────────────────────┴──────┴──────────────┴───────┘
```

#### fill progress
```sql
SELECT elapsed, read_rows, written_rows FROM system.processes WHERE query LIKE 'INSERT%' FORMAT PrettyCompactMonoBlock; SELECT formatReadableSize(free_space) FROM system.disks
```
```
13.20 GiB
```

### T5 conclusions (25.3 measured)
- (a) `ALTER TABLE bench.h REPLACE PARTITION 202609 FROM bench.c` with an MV attached to `bench.h`: the MV did **NOT** fire (h_cnt stayed at 1 row; part_log shows a NewPart on `h` with 4 rows and nothing on `h_cnt`). h's 202609 went 6 -> 4 rows (replaced), c kept its 4 rows (source untouched by REPLACE).
- (b) cross-storage-policy ATTACH PARTITION FROM: SKIPPED, only one storage policy on this server.
- (c) `min_age_to_force_merge_seconds=60, min_age_to_force_merge_on_partition_only=1`: with merges stopped, 20 parts were created in the closed partition and 2 in the open one; after START MERGES both the age table AND the control collapsed the 20 old parts in a single 20-way merge within 2 s (the regular selector already lowers its base for parts older than ~10 s, so the closed-partition case is NOT a discriminator). The discriminator is the open partition: its 2 parts (inserted 15:03:13) were merged in the age table at 15:04:17, i.e. exactly when they became > 60 s old, while the control still had 2 parts 100 s later. So the setting forces a merge of ANY partition all of whose parts are older than 60 s — "partition only" means "all parts of the partition aged", not "closed partition"; a partition that is still receiving inserts is spared only while some part in it is younger than the threshold. All merges are logged as `merge_reason=RegularMerge` (no distinct reason for age-forced).

#### disk before OPTIMIZE
```sql
SELECT formatReadableSize(free_space) FROM system.disks
```
```
13.20 GiB
```

### T1 mint selection and query passes
Row-count note: `trades_day` 40,067,604 vs `trades_month` 40,066,743 rows after fill (861 fewer in month) — ReplacingMergeTree(block_time) collapsed more duplicate keys in the month table because its background merges spanned more of the data; the source `pulse.trades` still contains those duplicates.

Two passes were run per table: **pass "pre"** on the tables as left by the fill + background merges (day: 86 parts, 2..8 per partition; month: 11 parts), and **pass "post"** after `OPTIMIZE TABLE ... FINAL` (1 part per partition). Each shape was executed twice (p1 cold-ish, p2 warm); rows/marks/parts are identical between p1 and p2, durations are reported from p2. Tier definitions adapted to the 19-day window: A = traded on >= 15 of the 19 days, B = 3..10 days, C = exactly 1 day; only mints with >= 200 trades were eligible; 5 per tier picked deterministically by `cityHash64(mint)`.

#### T1 mint tiers (bench.trades_day)
```sql
CREATE TABLE bench.mints ENGINE=Memory AS
SELECT tier, mint, days, n, min_slot, max_slot FROM (
  SELECT multiIf(days>=15,'A',days BETWEEN 3 AND 10,'B',days=1,'C','-') tier, mint, days, n, min_slot, max_slot,
         row_number() OVER (PARTITION BY tier ORDER BY cityHash64(mint)) rn
  FROM (SELECT mint, uniqExact(toYYYYMMDD(block_time)) days, count() n, min(slot) min_slot, max(slot) max_slot FROM bench.trades_day GROUP BY mint HAVING n >= 200)
) WHERE tier != '-' AND rn <= 5 ORDER BY tier, rn
SETTINGS max_threads=2, max_memory_usage=5000000000, max_execution_time=0;
SELECT * FROM bench.mints FORMAT PrettyCompactMonoBlock;
```
```
    ┌─tier─┬─mint─────────────────────────────────────────┬─days─┬────n─┬──min_slot─┬──max_slot─┐
 1. │ A    │ Ckit5s1Cpc3RdMh1HrhfW2nAy4PnkkgjXgXMeykbpump │   19 │ 2386 │ 445118346 │ 450317892 │
 2. │ A    │ CudisfkgWvMKnZ3TWf6iCuHm8pN2ikXhDcWytwz6f6RN │   19 │  405 │ 445128812 │ 450317228 │
 3. │ A    │ 757jFkG6Y65ghwubn921XL4kQKXZ4vAgU1nhfTEKtMwo │   16 │  342 │ 445116902 │ 450066510 │
 4. │ A    │ 6mYcNBqiior9gYj4S4x2jDnd3JjggmGvax4wYhUphga  │   15 │  245 │ 445178371 │ 450083363 │
 5. │ A    │ FW9p66Bsgdp5fNYdfEuseNBin8Zw3Ziqm5R1jHmXpump │   19 │  871 │ 445117962 │ 450299195 │
 6. │ B    │ DLjYLgKN8HTVMTGvV1L3v8BLTupeJBBq5dB5nZWgyeEu │    3 │ 1796 │ 448381390 │ 450296527 │
 7. │ B    │ EXPquAt51j4i3uD2fvfLSUCtoyZjB4zfmHq8ySgUpump │    4 │ 1287 │ 447607673 │ 449545660 │
 8. │ B    │ 2ACXK55aGTxDLbcujV3GW2EoFYDdLkBtqLd9KRFNpump │    3 │  739 │ 446876850 │ 447510435 │
 9. │ B    │ 4TBkz8gNxE4D3cLorHLQnh8G4F17LZa4Sdg999gJpump │    4 │  360 │ 446097563 │ 447013623 │
10. │ B    │ oo9m2y2XzG1Az3B2BUtvjPqd4RJTmzsynV74fLqpump  │    5 │  689 │ 446299978 │ 447735893 │
11. │ C    │ GZU8jzQtMYdH8BaeLNVfyuacGNbLfTtHhr1L9knNpump │    1 │ 1101 │ 448591367 │ 448633710 │
12. │ C    │ Hn7fUYuKKqYTWS3sAL6wPLWcxmQvsmoPyi9mSpwzg1Lc │    1 │  614 │ 446987689 │ 446988027 │
13. │ C    │ 5q7C2R9Jok73JCyGg3BhGiC9ioyQrUgHbhFejjhQzzhe │    1 │ 1827 │ 448868104 │ 448868774 │
14. │ C    │ 46psgT6rPDpWw4QsXTSWWmQLLJH7Nt9ywFsehP6opump │    1 │  672 │ 447497908 │ 447532932 │
15. │ C    │ C2R18WC2nLwag9JdnyNs2eg7ZcWjUEnS7WpoirwYJQ1p │    1 │  665 │ 446517906 │ 446518275 │
    └──────┴──────────────────────────────────────────────┴──────┴──────┴───────────┴───────────┘
```

#### T1 tier population (all mints with >=200 trades)
```sql
SELECT multiIf(days>=15,'A (>=15 of 19 days)',days BETWEEN 3 AND 10,'B (3-10 days)',days=1,'C (1 day)','other') tier, count() mints, quantileExact(0.5)(n) median_trades FROM (SELECT mint, uniqExact(toYYYYMMDD(block_time)) days, count() n FROM bench.trades_day GROUP BY mint HAVING n >= 200) GROUP BY tier ORDER BY tier FORMAT PrettyCompactMonoBlock SETTINGS max_threads=2, max_memory_usage=5000000000, max_execution_time=0
```
```
   ┌─tier────────────────┬─mints─┬─median_trades─┐
1. │ A (>=15 of 19 days) │   333 │           763 │
2. │ B (3-10 days)       │  2787 │          1143 │
3. │ C (1 day)           │  8610 │           645 │
4. │ other               │  3282 │           545 │
   └─────────────────────┴───────┴───────────────┘
```

OPTIMIZE bench.trades_day FINAL started 2026-09-30T15:08:36Z




#### T1 sanity: p1 vs p2 identical rows/marks?
```sql
WITH splitByChar('_', log_comment) AS p SELECT countIf(p[7]='p1') p1, countIf(p[7]='p2') p2, uniqExact(arrayStringConcat(arraySlice(p,1,6),'_')) combos, sum(read_rows) FROM system.query_log WHERE type='QueryFinish' AND log_comment LIKE 'pre\_%' GROUP BY () FORMAT PrettyCompactMonoBlock
```
```
   ┌─p1─┬─p2─┬─combos─┬─sum(read_rows)─┐
1. │  0 │  0 │    300 │      574319816 │
   └────┴────┴────────┴────────────────┘
```

(aggregation SQL corrected: log_comment has 6 '_' fields: pass_table_tier_idx_shape_passno)

#### T1 PRE-OPTIMIZE: per shape, day vs month (median/max over 15 mints, pass p2)
```sql
WITH splitByChar('_', log_comment) AS p
SELECT p[1] pass, p[5] shape, p[2] tbl,
       count() n,
       quantileExact(0.5)(read_rows) rows_med, max(read_rows) rows_max,
       quantileExact(0.5)(ProfileEvents['SelectedMarks']) marks_med, max(ProfileEvents['SelectedMarks']) marks_max,
       quantileExact(0.5)(ProfileEvents['SelectedParts']) parts_med, max(ProfileEvents['SelectedParts']) parts_max,
       quantileExact(0.5)(ProfileEvents['SelectedRanges']) ranges_med,
       formatReadableSize(quantileExact(0.5)(read_bytes)) bytes_med, formatReadableSize(max(read_bytes)) bytes_max,
       quantileExact(0.5)(query_duration_ms) ms_med, max(query_duration_ms) ms_max
FROM system.query_log
WHERE type='QueryFinish' AND log_comment LIKE 'pre\_%' AND p[6]='p2'
GROUP BY pass, shape, tbl ORDER BY shape, tbl FORMAT PrettyCompactMonoBlock
```
```
    ┌─pass─┬─shape─┬─tbl───┬──n─┬─rows_med─┬─rows_max─┬─marks_med─┬─marks_max─┬─parts_med─┬─parts_max─┬─ranges_med─┬─bytes_med──┬─bytes_max──┬─ms_med─┬─ms_max─┐
 1. │ pre  │ a     │ day   │ 15 │   368640 │   393216 │        45 │        48 │        45 │        48 │         45 │ 18.58 MiB  │ 19.81 MiB  │     15 │     20 │
 2. │ pre  │ a     │ month │ 15 │    49152 │    57344 │         6 │         7 │         6 │         6 │          6 │ 2.48 MiB   │ 2.90 MiB   │      4 │      4 │
 3. │ pre  │ b     │ day   │ 15 │   221184 │   311296 │        27 │        38 │        27 │        38 │         27 │ 12.85 MiB  │ 17.74 MiB  │     17 │     20 │
 4. │ pre  │ b     │ month │ 15 │    49152 │    57344 │         6 │         7 │         6 │         6 │          6 │ 2.86 MiB   │ 3.34 MiB   │      5 │      5 │
 5. │ pre  │ c     │ day   │ 15 │   368640 │   393216 │        45 │        48 │        45 │        48 │         45 │ 20.63 MiB  │ 33.71 MiB  │     21 │     35 │
 6. │ pre  │ c     │ month │ 15 │    49152 │    49152 │         6 │         7 │         6 │         6 │          6 │ 3.30 MiB   │ 4.98 MiB   │      5 │      8 │
 7. │ pre  │ d     │ day   │ 15 │  1543481 │  2418653 │       191 │       297 │         2 │         8 │         32 │ 11.78 MiB  │ 18.45 MiB  │     20 │     27 │
 8. │ pre  │ d     │ month │ 15 │ 16351394 │ 26081528 │      2003 │      3197 │         1 │         5 │        511 │ 124.75 MiB │ 198.99 MiB │     71 │    109 │
 9. │ pre  │ e     │ day   │ 15 │    57344 │    73728 │         7 │         9 │         7 │         9 │          7 │ 3.33 MiB   │ 4.28 MiB   │      6 │      6 │
10. │ pre  │ e     │ month │ 15 │    32768 │    40960 │         4 │         5 │         4 │         4 │          4 │ 1.90 MiB   │ 2.38 MiB   │      4 │      4 │
    └──────┴───────┴───────┴────┴──────────┴──────────┴───────────┴───────────┴───────────┴───────────┴────────────┴────────────┴────────────┴────────┴────────┘
```

#### T1 PRE-OPTIMIZE: per shape x tier
```sql
WITH splitByChar('_', log_comment) AS p
SELECT p[1] pass, p[5] shape, p[3] tier, p[2] tbl, count() n,
       quantileExact(0.5)(read_rows) rows_med, max(read_rows) rows_max,
       quantileExact(0.5)(ProfileEvents['SelectedMarks']) marks_med, max(ProfileEvents['SelectedMarks']) marks_max,
       quantileExact(0.5)(ProfileEvents['SelectedParts']) parts_med, max(ProfileEvents['SelectedParts']) parts_max,
       quantileExact(0.5)(query_duration_ms) ms_med, max(query_duration_ms) ms_max
FROM system.query_log
WHERE type='QueryFinish' AND log_comment LIKE 'pre\_%' AND p[6]='p2'
GROUP BY pass, shape, tier, tbl ORDER BY shape, tier, tbl FORMAT PrettyCompactMonoBlock
```
```
    ┌─pass─┬─shape─┬─tier─┬─tbl───┬─n─┬─rows_med─┬─rows_max─┬─marks_med─┬─marks_max─┬─parts_med─┬─parts_max─┬─ms_med─┬─ms_max─┐
 1. │ pre  │ a     │ A    │ day   │ 5 │   376832 │   385024 │        46 │        47 │        46 │        47 │     15 │     20 │
 2. │ pre  │ a     │ A    │ month │ 5 │    49152 │    57344 │         6 │         7 │         6 │         6 │      4 │      4 │
 3. │ pre  │ a     │ B    │ day   │ 5 │   360448 │   376832 │        44 │        46 │        44 │        46 │     14 │     15 │
 4. │ pre  │ a     │ B    │ month │ 5 │    49152 │    57334 │         6 │         7 │         6 │         6 │      4 │      4 │
 5. │ pre  │ a     │ C    │ day   │ 5 │   368640 │   393216 │        45 │        48 │        45 │        48 │     14 │     15 │
 6. │ pre  │ a     │ C    │ month │ 5 │    49152 │    57344 │         6 │         7 │         6 │         6 │      4 │      4 │
 7. │ pre  │ b     │ A    │ day   │ 5 │   229376 │   237568 │        28 │        29 │        28 │        29 │     18 │     18 │
 8. │ pre  │ b     │ A    │ month │ 5 │    49152 │    57344 │         6 │         7 │         6 │         6 │      5 │      5 │
 9. │ pre  │ b     │ B    │ day   │ 5 │   178025 │   278528 │        24 │        34 │        24 │        34 │     16 │     19 │
10. │ pre  │ b     │ B    │ month │ 5 │    49151 │    49152 │         6 │         6 │         6 │         6 │      5 │      5 │
11. │ pre  │ b     │ C    │ day   │ 5 │   228837 │   311296 │        28 │        38 │        28 │        38 │     17 │     20 │
12. │ pre  │ b     │ C    │ month │ 5 │    49152 │    49152 │         6 │         6 │         6 │         6 │      5 │      5 │
13. │ pre  │ c     │ A    │ day   │ 5 │   376832 │   385024 │        46 │        47 │        46 │        47 │     32 │     35 │
14. │ pre  │ c     │ A    │ month │ 5 │    49152 │    49152 │         6 │         7 │         6 │         6 │      7 │      8 │
15. │ pre  │ c     │ B    │ day   │ 5 │   360448 │   376832 │        44 │        46 │        44 │        46 │     21 │     27 │
16. │ pre  │ c     │ B    │ month │ 5 │    49151 │    49152 │         6 │         7 │         6 │         6 │      5 │      6 │
17. │ pre  │ c     │ C    │ day   │ 5 │   368640 │   393216 │        45 │        48 │        45 │        48 │     19 │     20 │
18. │ pre  │ c     │ C    │ month │ 5 │    49152 │    49152 │         6 │         7 │         6 │         6 │      5 │      5 │
19. │ pre  │ d     │ A    │ day   │ 5 │   489481 │   546825 │        61 │        68 │         2 │         2 │     16 │     17 │
20. │ pre  │ d     │ A    │ month │ 5 │  3826723 │ 11138561 │       468 │      1363 │         1 │         1 │     28 │     57 │
21. │ pre  │ d     │ B    │ day   │ 5 │  1585309 │  1777329 │       196 │       220 │         6 │         8 │     20 │     27 │
22. │ pre  │ d     │ B    │ month │ 5 │ 21867863 │ 26081528 │      2680 │      3197 │         3 │         5 │     93 │    105 │
23. │ pre  │ d     │ C    │ day   │ 5 │  1625054 │  2418653 │       201 │       297 │         3 │         8 │     22 │     23 │
24. │ pre  │ d     │ C    │ month │ 5 │ 25487317 │ 26039095 │      3124 │      3191 │         5 │         5 │    100 │    109 │
25. │ pre  │ e     │ A    │ day   │ 5 │    65536 │    65536 │         8 │         8 │         8 │         8 │      6 │      6 │
26. │ pre  │ e     │ A    │ month │ 5 │    32768 │    40960 │         4 │         5 │         4 │         4 │      4 │      4 │
27. │ pre  │ e     │ B    │ day   │ 5 │    57344 │    65536 │         7 │         8 │         7 │         8 │      5 │      6 │
28. │ pre  │ e     │ B    │ month │ 5 │    32768 │    32768 │         4 │         4 │         4 │         4 │      4 │      4 │
29. │ pre  │ e     │ C    │ day   │ 5 │    57344 │    73728 │         7 │         9 │         7 │         9 │      5 │      6 │
30. │ pre  │ e     │ C    │ month │ 5 │    32768 │    32768 │         4 │         4 │         4 │         4 │      4 │      4 │
    └──────┴───────┴──────┴───────┴───┴──────────┴──────────┴───────────┴───────────┴───────────┴───────────┴────────┴────────┘
```

#### T1 PRE-OPTIMIZE: raw per query (both passes)
```sql
WITH splitByChar('_', log_comment) AS p
SELECT log_comment, read_rows, ProfileEvents['SelectedParts'] parts, ProfileEvents['SelectedMarks'] marks, ProfileEvents['SelectedRanges'] ranges, formatReadableSize(read_bytes) bytes, query_duration_ms ms, result_rows
FROM system.query_log WHERE type='QueryFinish' AND log_comment LIKE 'pre\_%' ORDER BY p[5], p[3], toUInt32(p[4]), p[2], p[6] FORMAT PrettyCompactMonoBlock
```
```
     ┌─log_comment─────────┬─read_rows─┬─parts─┬─marks─┬─ranges─┬─bytes──────┬──ms─┬─result_rows─┐
  1. │ pre_day_A_1_a_p1    │    385024 │    47 │    47 │     47 │ 19.40 MiB  │  16 │           1 │
  2. │ pre_day_A_1_a_p2    │    385024 │    47 │    47 │     47 │ 19.40 MiB  │  15 │           1 │
  3. │ pre_month_A_1_a_p1  │     57344 │     6 │     7 │      6 │ 2.90 MiB   │  10 │           1 │
  4. │ pre_month_A_1_a_p2  │     57344 │     6 │     7 │      6 │ 2.90 MiB   │   4 │           1 │
  5. │ pre_day_A_2_a_p1    │    376832 │    46 │    46 │     46 │ 18.98 MiB  │  14 │           1 │
  6. │ pre_day_A_2_a_p2    │    376832 │    46 │    46 │     46 │ 18.98 MiB  │  20 │           1 │
  7. │ pre_month_A_2_a_p1  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   5 │           1 │
  8. │ pre_month_A_2_a_p2  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
  9. │ pre_day_A_3_a_p1    │    376832 │    46 │    46 │     46 │ 18.98 MiB  │  14 │           1 │
 10. │ pre_day_A_3_a_p2    │    376832 │    46 │    46 │     46 │ 18.98 MiB  │  15 │           1 │
 11. │ pre_month_A_3_a_p1  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   5 │           1 │
 12. │ pre_month_A_3_a_p2  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 13. │ pre_day_A_4_a_p1    │    376832 │    46 │    46 │     46 │ 18.98 MiB  │  15 │           1 │
 14. │ pre_day_A_4_a_p2    │    376832 │    46 │    46 │     46 │ 18.98 MiB  │  15 │           1 │
 15. │ pre_month_A_4_a_p1  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   5 │           1 │
 16. │ pre_month_A_4_a_p2  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 17. │ pre_day_A_5_a_p1    │    356201 │    44 │    44 │     44 │ 17.93 MiB  │  14 │           1 │
 18. │ pre_day_A_5_a_p2    │    356201 │    44 │    44 │     44 │ 17.93 MiB  │  14 │           1 │
 19. │ pre_month_A_5_a_p1  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   5 │           1 │
 20. │ pre_month_A_5_a_p2  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 21. │ pre_day_B_6_a_p1    │    376832 │    46 │    46 │     46 │ 18.99 MiB  │  14 │           1 │
 22. │ pre_day_B_6_a_p2    │    376832 │    46 │    46 │     46 │ 18.99 MiB  │  14 │           1 │
 23. │ pre_month_B_6_a_p1  │     57334 │     6 │     7 │      6 │ 2.90 MiB   │   5 │           1 │
 24. │ pre_month_B_6_a_p2  │     57334 │     6 │     7 │      6 │ 2.90 MiB   │   4 │           1 │
 25. │ pre_day_B_7_a_p1    │    360448 │    44 │    44 │     44 │ 18.15 MiB  │  14 │           1 │
 26. │ pre_day_B_7_a_p2    │    360448 │    44 │    44 │     44 │ 18.15 MiB  │  15 │           1 │
 27. │ pre_month_B_7_a_p1  │     49118 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 28. │ pre_month_B_7_a_p2  │     49118 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 29. │ pre_day_B_8_a_p1    │    270336 │    33 │    33 │     33 │ 13.65 MiB  │  13 │           1 │
 30. │ pre_day_B_8_a_p2    │    270336 │    33 │    33 │     33 │ 13.65 MiB  │  13 │           1 │
 31. │ pre_month_B_8_a_p1  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   5 │           1 │
 32. │ pre_month_B_8_a_p2  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 33. │ pre_day_B_9_a_p1    │    368640 │    45 │    45 │     45 │ 18.58 MiB  │  15 │           1 │
 34. │ pre_day_B_9_a_p2    │    368640 │    45 │    45 │     45 │ 18.58 MiB  │  15 │           1 │
 35. │ pre_month_B_9_a_p1  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   5 │           1 │
 36. │ pre_month_B_9_a_p2  │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 37. │ pre_day_B_10_a_p1   │    275428 │    36 │    36 │     36 │ 13.67 MiB  │  14 │           1 │
 38. │ pre_day_B_10_a_p2   │    275428 │    36 │    36 │     36 │ 13.67 MiB  │  14 │           1 │
 39. │ pre_month_B_10_a_p1 │     49151 │     6 │     6 │      6 │ 2.44 MiB   │   4 │           1 │
 40. │ pre_month_B_10_a_p2 │     49151 │     6 │     6 │      6 │ 2.44 MiB   │   4 │           1 │
 41. │ pre_day_C_11_a_p1   │    347738 │    43 │    43 │     43 │ 17.51 MiB  │  14 │           1 │
 42. │ pre_day_C_11_a_p2   │    347738 │    43 │    43 │     43 │ 17.51 MiB  │  14 │           1 │
 43. │ pre_month_C_11_a_p1 │     57344 │     6 │     7 │      6 │ 2.90 MiB   │   5 │           1 │
 44. │ pre_month_C_11_a_p2 │     57344 │     6 │     7 │      6 │ 2.90 MiB   │   4 │           1 │
 45. │ pre_day_C_12_a_p1   │    335333 │    41 │    41 │     41 │ 16.87 MiB  │  14 │           1 │
 46. │ pre_day_C_12_a_p2   │    335333 │    41 │    41 │     41 │ 16.87 MiB  │  14 │           1 │
 47. │ pre_month_C_12_a_p1 │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 48. │ pre_month_C_12_a_p2 │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 49. │ pre_day_C_13_a_p1   │    368640 │    45 │    45 │     45 │ 18.57 MiB  │  21 │           1 │
 50. │ pre_day_C_13_a_p2   │    368640 │    45 │    45 │     45 │ 18.57 MiB  │  14 │           1 │
 51. │ pre_month_C_13_a_p1 │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   5 │           1 │
 52. │ pre_month_C_13_a_p2 │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 53. │ pre_day_C_14_a_p1   │    368640 │    45 │    45 │     45 │ 18.58 MiB  │  17 │           1 │
 54. │ pre_day_C_14_a_p2   │    368640 │    45 │    45 │     45 │ 18.58 MiB  │  15 │           1 │
 55. │ pre_month_C_14_a_p1 │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   5 │           1 │
 56. │ pre_month_C_14_a_p2 │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 57. │ pre_day_C_15_a_p1   │    393216 │    48 │    48 │     48 │ 19.81 MiB  │  15 │           1 │
 58. │ pre_day_C_15_a_p2   │    393216 │    48 │    48 │     48 │ 19.81 MiB  │  15 │           1 │
 59. │ pre_month_C_15_a_p1 │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 60. │ pre_month_C_15_a_p2 │     49152 │     6 │     6 │      6 │ 2.48 MiB   │   4 │           1 │
 61. │ pre_day_A_1_b_p1    │    229376 │    28 │    28 │     28 │ 13.32 MiB  │  39 │           1 │
 62. │ pre_day_A_1_b_p2    │    229376 │    28 │    28 │     28 │ 13.32 MiB  │  17 │           1 │
 63. │ pre_month_A_1_b_p1  │     57344 │     6 │     7 │      6 │ 3.34 MiB   │   9 │           1 │
 64. │ pre_month_A_1_b_p2  │     57344 │     6 │     7 │      6 │ 3.34 MiB   │   5 │           1 │
 65. │ pre_day_A_2_b_p1    │    221184 │    27 │    27 │     27 │ 12.85 MiB  │  18 │           1 │
 66. │ pre_day_A_2_b_p2    │    221184 │    27 │    27 │     27 │ 12.85 MiB  │  18 │           1 │
 67. │ pre_month_A_2_b_p1  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 68. │ pre_month_A_2_b_p2  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 69. │ pre_day_A_3_b_p1    │    237568 │    29 │    29 │     29 │ 13.51 MiB  │  18 │           1 │
 70. │ pre_day_A_3_b_p2    │    237568 │    29 │    29 │     29 │ 13.51 MiB  │  18 │           1 │
 71. │ pre_month_A_3_b_p1  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   6 │           1 │
 72. │ pre_month_A_3_b_p2  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 73. │ pre_day_A_4_b_p1    │    237568 │    29 │    29 │     29 │ 13.80 MiB  │  18 │           1 │
 74. │ pre_day_A_4_b_p2    │    237568 │    29 │    29 │     29 │ 13.80 MiB  │  18 │           1 │
 75. │ pre_month_A_4_b_p1  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   6 │           1 │
 76. │ pre_month_A_4_b_p2  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 77. │ pre_day_A_5_b_p1    │    212724 │    26 │    26 │     26 │ 12.35 MiB  │  17 │           1 │
 78. │ pre_day_A_5_b_p2    │    212724 │    26 │    26 │     26 │ 12.35 MiB  │  17 │           1 │
 79. │ pre_month_A_5_b_p1  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   6 │           1 │
 80. │ pre_month_A_5_b_p2  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 81. │ pre_day_B_6_b_p1    │     98304 │    12 │    12 │     12 │ 5.71 MiB   │  14 │           1 │
 82. │ pre_day_B_6_b_p2    │     98304 │    12 │    12 │     12 │ 5.71 MiB   │  14 │           1 │
 83. │ pre_month_B_6_b_p1  │     40960 │     5 │     5 │      5 │ 2.38 MiB   │   5 │           1 │
 84. │ pre_month_B_6_b_p2  │     40960 │     5 │     5 │      5 │ 2.38 MiB   │   5 │           1 │
 85. │ pre_day_B_7_b_p1    │    155648 │    19 │    19 │     19 │ 9.04 MiB   │  16 │           1 │
 86. │ pre_day_B_7_b_p2    │    155648 │    19 │    19 │     19 │ 9.04 MiB   │  16 │           1 │
 87. │ pre_month_B_7_b_p1  │     49118 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 88. │ pre_month_B_7_b_p2  │     49118 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 89. │ pre_day_B_8_b_p1    │    204800 │    25 │    25 │     25 │ 11.90 MiB  │  16 │           1 │
 90. │ pre_day_B_8_b_p2    │    204800 │    25 │    25 │     25 │ 11.90 MiB  │  16 │           1 │
 91. │ pre_month_B_8_b_p1  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   6 │           1 │
 92. │ pre_month_B_8_b_p2  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 93. │ pre_day_B_9_b_p1    │    278528 │    34 │    34 │     34 │ 16.18 MiB  │  19 │           1 │
 94. │ pre_day_B_9_b_p2    │    278528 │    34 │    34 │     34 │ 16.18 MiB  │  19 │           1 │
 95. │ pre_month_B_9_b_p1  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 96. │ pre_month_B_9_b_p2  │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
 97. │ pre_day_B_10_b_p1   │    178025 │    24 │    24 │     24 │ 10.19 MiB  │  16 │           1 │
 98. │ pre_day_B_10_b_p2   │    178025 │    24 │    24 │     24 │ 10.19 MiB  │  16 │           1 │
 99. │ pre_month_B_10_b_p1 │     49151 │     6 │     6 │      6 │ 2.81 MiB   │   5 │           1 │
100. │ pre_month_B_10_b_p2 │     49151 │     6 │     6 │      6 │ 2.81 MiB   │   5 │           1 │
101. │ pre_day_C_11_b_p1   │    131072 │    16 │    16 │     16 │ 7.61 MiB   │  15 │           1 │
102. │ pre_day_C_11_b_p2   │    131072 │    16 │    16 │     16 │ 7.61 MiB   │  15 │           1 │
103. │ pre_month_C_11_b_p1 │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   7 │           1 │
104. │ pre_month_C_11_b_p2 │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
105. │ pre_day_C_12_b_p1   │    228837 │    28 │    28 │     28 │ 12.92 MiB  │  17 │           1 │
106. │ pre_day_C_12_b_p2   │    228837 │    28 │    28 │     28 │ 12.92 MiB  │  17 │           1 │
107. │ pre_month_C_12_b_p1 │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
108. │ pre_month_C_12_b_p2 │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
109. │ pre_day_C_13_b_p1   │    131072 │    16 │    16 │     16 │ 7.61 MiB   │  15 │           1 │
110. │ pre_day_C_13_b_p2   │    131072 │    16 │    16 │     16 │ 7.61 MiB   │  14 │           1 │
111. │ pre_month_C_13_b_p1 │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
112. │ pre_month_C_13_b_p2 │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   4 │           1 │
113. │ pre_day_C_14_b_p1   │    229376 │    28 │    28 │     28 │ 13.33 MiB  │  18 │           1 │
114. │ pre_day_C_14_b_p2   │    229376 │    28 │    28 │     28 │ 13.33 MiB  │  18 │           1 │
115. │ pre_month_C_14_b_p1 │     49152 │     6 │     6 │      6 │ 2.60 MiB   │   5 │           1 │
116. │ pre_month_C_14_b_p2 │     49152 │     6 │     6 │      6 │ 2.60 MiB   │   4 │           1 │
117. │ pre_day_C_15_b_p1   │    311296 │    38 │    38 │     38 │ 17.74 MiB  │  20 │           1 │
118. │ pre_day_C_15_b_p2   │    311296 │    38 │    38 │     38 │ 17.74 MiB  │  20 │           1 │
119. │ pre_month_C_15_b_p1 │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   4 │           1 │
120. │ pre_month_C_15_b_p2 │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   5 │           1 │
121. │ pre_day_A_1_c_p1    │    385024 │    47 │    47 │     47 │ 33.35 MiB  │ 107 │          50 │
122. │ pre_day_A_1_c_p2    │    385024 │    47 │    47 │     47 │ 33.35 MiB  │  33 │          50 │
123. │ pre_month_A_1_c_p1  │     49152 │     6 │     7 │      6 │ 3.89 MiB   │  31 │          50 │
124. │ pre_month_A_1_c_p2  │     49152 │     6 │     7 │      6 │ 3.89 MiB   │   7 │          50 │
125. │ pre_day_A_2_c_p1    │    376832 │    46 │    46 │     46 │ 33.71 MiB  │  62 │          50 │
126. │ pre_day_A_2_c_p2    │    376832 │    46 │    46 │     46 │ 33.71 MiB  │  32 │          50 │
127. │ pre_month_A_2_c_p1  │     49152 │     6 │     6 │      6 │ 4.62 MiB   │  20 │          50 │
128. │ pre_month_A_2_c_p2  │     49152 │     6 │     6 │      6 │ 4.62 MiB   │   7 │          50 │
129. │ pre_day_A_3_c_p1    │    376832 │    46 │    46 │     46 │ 28.53 MiB  │  80 │          50 │
130. │ pre_day_A_3_c_p2    │    376832 │    46 │    46 │     46 │ 28.53 MiB  │  30 │          50 │
131. │ pre_month_A_3_c_p1  │     49152 │     6 │     6 │      6 │ 3.57 MiB   │  18 │          50 │
132. │ pre_month_A_3_c_p2  │     49152 │     6 │     6 │      6 │ 3.57 MiB   │   6 │          50 │
133. │ pre_day_A_4_c_p1    │    376832 │    46 │    46 │     46 │ 28.27 MiB  │  75 │          50 │
134. │ pre_day_A_4_c_p2    │    376832 │    46 │    46 │     46 │ 28.27 MiB  │  29 │          50 │
135. │ pre_month_A_4_c_p1  │     49152 │     6 │     6 │      6 │ 3.99 MiB   │  14 │          50 │
136. │ pre_month_A_4_c_p2  │     49152 │     6 │     6 │      6 │ 3.99 MiB   │   7 │          50 │
137. │ pre_day_A_5_c_p1    │    356201 │    44 │    44 │     44 │ 33.53 MiB  │ 124 │          50 │
138. │ pre_day_A_5_c_p2    │    356201 │    44 │    44 │     44 │ 33.53 MiB  │  35 │          50 │
139. │ pre_month_A_5_c_p1  │     49152 │     6 │     6 │      6 │ 4.98 MiB   │  18 │          50 │
140. │ pre_month_A_5_c_p2  │     49152 │     6 │     6 │      6 │ 4.98 MiB   │   8 │          50 │
141. │ pre_day_B_6_c_p1    │    376832 │    46 │    46 │     46 │ 21.01 MiB  │  27 │          50 │
142. │ pre_day_B_6_c_p2    │    376832 │    46 │    46 │     46 │ 21.01 MiB  │  21 │          50 │
143. │ pre_month_B_6_c_p1  │     49143 │     6 │     7 │      6 │ 2.76 MiB   │   8 │          50 │
144. │ pre_month_B_6_c_p2  │     49143 │     6 │     7 │      6 │ 2.76 MiB   │   5 │          50 │
145. │ pre_day_B_7_c_p1    │    360448 │    44 │    44 │     44 │ 20.19 MiB  │  49 │          50 │
146. │ pre_day_B_7_c_p2    │    360448 │    44 │    44 │     44 │ 20.19 MiB  │  21 │          50 │
147. │ pre_month_B_7_c_p1  │     49118 │     6 │     6 │      6 │ 4.12 MiB   │  11 │          50 │
148. │ pre_month_B_7_c_p2  │     49118 │     6 │     6 │      6 │ 4.12 MiB   │   5 │          50 │
149. │ pre_day_B_8_c_p1    │    270336 │    33 │    33 │     33 │ 14.04 MiB  │  27 │          50 │
150. │ pre_day_B_8_c_p2    │    270336 │    33 │    33 │     33 │ 14.04 MiB  │  18 │          50 │
151. │ pre_month_B_8_c_p1  │     49152 │     6 │     6 │      6 │ 3.03 MiB   │  15 │          50 │
152. │ pre_month_B_8_c_p2  │     49152 │     6 │     6 │      6 │ 3.03 MiB   │   6 │          50 │
153. │ pre_day_B_9_c_p1    │    368640 │    45 │    45 │     45 │ 21.22 MiB  │  40 │          50 │
154. │ pre_day_B_9_c_p2    │    368640 │    45 │    45 │     45 │ 21.22 MiB  │  27 │          50 │
155. │ pre_month_B_9_c_p1  │     49152 │     6 │     6 │      6 │ 2.66 MiB   │  13 │          50 │
156. │ pre_month_B_9_c_p2  │     49152 │     6 │     6 │      6 │ 2.66 MiB   │   5 │          50 │
157. │ pre_day_B_10_c_p1   │    275428 │    36 │    36 │     36 │ 15.01 MiB  │  40 │          50 │
158. │ pre_day_B_10_c_p2   │    275428 │    36 │    36 │     36 │ 15.01 MiB  │  19 │          50 │
159. │ pre_month_B_10_c_p1 │     49151 │     6 │     6 │      6 │ 3.67 MiB   │  15 │          50 │
160. │ pre_month_B_10_c_p2 │     49151 │     6 │     6 │      6 │ 3.67 MiB   │   6 │          50 │
161. │ pre_day_C_11_c_p1   │    347738 │    43 │    43 │     43 │ 18.32 MiB  │  20 │          50 │
162. │ pre_day_C_11_c_p2   │    347738 │    43 │    43 │     43 │ 18.32 MiB  │  19 │          50 │
163. │ pre_month_C_11_c_p1 │     49152 │     6 │     7 │      6 │ 2.58 MiB   │  13 │          50 │
164. │ pre_month_C_11_c_p2 │     49152 │     6 │     7 │      6 │ 2.58 MiB   │   5 │          50 │
165. │ pre_day_C_12_c_p1   │    335333 │    41 │    41 │     41 │ 17.69 MiB  │  20 │          50 │
166. │ pre_day_C_12_c_p2   │    335333 │    41 │    41 │     41 │ 17.69 MiB  │  18 │          50 │
167. │ pre_month_C_12_c_p1 │     49152 │     6 │     6 │      6 │ 2.82 MiB   │   7 │          50 │
168. │ pre_month_C_12_c_p2 │     49152 │     6 │     6 │      6 │ 2.82 MiB   │   5 │          50 │
169. │ pre_day_C_13_c_p1   │    368640 │    45 │    45 │     45 │ 18.76 MiB  │  20 │          50 │
170. │ pre_day_C_13_c_p2   │    368640 │    45 │    45 │     45 │ 18.76 MiB  │  18 │          50 │
171. │ pre_month_C_13_c_p1 │     49152 │     6 │     6 │      6 │ 3.30 MiB   │   7 │          50 │
172. │ pre_month_C_13_c_p2 │     49152 │     6 │     6 │      6 │ 3.30 MiB   │   5 │          50 │
173. │ pre_day_C_14_c_p1   │    368640 │    45 │    45 │     45 │ 18.71 MiB  │  21 │          50 │
174. │ pre_day_C_14_c_p2   │    368640 │    45 │    45 │     45 │ 18.71 MiB  │  19 │          50 │
175. │ pre_month_C_14_c_p1 │     49152 │     6 │     6 │      6 │ 2.78 MiB   │   8 │          50 │
176. │ pre_month_C_14_c_p2 │     49152 │     6 │     6 │      6 │ 2.78 MiB   │   4 │          50 │
177. │ pre_day_C_15_c_p1   │    393216 │    48 │    48 │     48 │ 20.63 MiB  │  22 │          50 │
178. │ pre_day_C_15_c_p2   │    393216 │    48 │    48 │     48 │ 20.63 MiB  │  20 │          50 │
179. │ pre_month_C_15_c_p1 │     49152 │     6 │     6 │      6 │ 3.30 MiB   │   7 │          50 │
180. │ pre_month_C_15_c_p2 │     49152 │     6 │     6 │      6 │ 3.30 MiB   │   5 │          50 │
181. │ pre_day_A_1_d_p1    │    489481 │     2 │    61 │     17 │ 3.73 MiB   │  34 │           1 │
182. │ pre_day_A_1_d_p2    │    489481 │     2 │    61 │     17 │ 3.73 MiB   │  16 │           1 │
183. │ pre_month_A_1_d_p1  │   3826723 │     1 │   468 │    367 │ 29.20 MiB  │ 274 │           1 │
184. │ pre_month_A_1_d_p2  │   3826723 │     1 │   468 │    367 │ 29.20 MiB  │  28 │           1 │
185. │ pre_day_A_2_d_p1    │    505865 │     2 │    63 │     16 │ 3.86 MiB   │  17 │           1 │
186. │ pre_day_A_2_d_p2    │    505865 │     2 │    63 │     16 │ 3.86 MiB   │  16 │           1 │
187. │ pre_month_A_2_d_p1  │   6263975 │     1 │   766 │    511 │ 47.79 MiB  │ 115 │           1 │
188. │ pre_month_A_2_d_p2  │   6263975 │     1 │   766 │    511 │ 47.79 MiB  │  39 │           1 │
189. │ pre_day_A_3_d_p1    │    481289 │     2 │    60 │     18 │ 3.67 MiB   │  17 │           1 │
190. │ pre_day_A_3_d_p2    │    481289 │     2 │    60 │     18 │ 3.67 MiB   │  16 │           1 │
191. │ pre_month_A_3_d_p1  │   3212847 │     1 │   393 │    324 │ 24.51 MiB  │  25 │           1 │
192. │ pre_month_A_3_d_p2  │   3212847 │     1 │   393 │    324 │ 24.51 MiB  │  25 │           1 │
193. │ pre_day_A_4_d_p1    │    546825 │     2 │    68 │     17 │ 4.17 MiB   │  19 │           1 │
194. │ pre_day_A_4_d_p2    │    546825 │     2 │    68 │     17 │ 4.17 MiB   │  17 │           1 │
195. │ pre_month_A_4_d_p1  │  11138561 │     1 │  1363 │    593 │ 84.98 MiB  │ 186 │           1 │
196. │ pre_month_A_4_d_p2  │  11138561 │     1 │  1363 │    593 │ 84.98 MiB  │  57 │           1 │
197. │ pre_day_A_5_d_p1    │    489481 │     2 │    61 │     17 │ 3.73 MiB   │  16 │           1 │
198. │ pre_day_A_5_d_p2    │    489481 │     2 │    61 │     17 │ 3.73 MiB   │  16 │           1 │
199. │ pre_month_A_5_d_p1  │   3662938 │     1 │   448 │    356 │ 27.95 MiB  │  27 │           1 │
200. │ pre_month_A_5_d_p2  │   3662938 │     1 │   448 │    356 │ 27.95 MiB  │  27 │           1 │
201. │ pre_day_B_6_d_p1    │   1777329 │     6 │   220 │     48 │ 13.56 MiB  │  22 │           1 │
202. │ pre_day_B_6_d_p2    │   1777329 │     6 │   220 │     48 │ 13.56 MiB  │  27 │           1 │
203. │ pre_month_B_6_d_p1  │  25994689 │     5 │  3186 │    579 │ 198.32 MiB │ 204 │           1 │
204. │ pre_month_B_6_d_p2  │  25994689 │     5 │  3186 │    579 │ 198.32 MiB │ 104 │           1 │
205. │ pre_day_B_7_d_p1    │   1585309 │     8 │   196 │     29 │ 12.09 MiB  │  20 │           1 │
206. │ pre_day_B_7_d_p2    │   1585309 │     8 │   196 │     29 │ 12.09 MiB  │  20 │           1 │
207. │ pre_month_B_7_d_p1  │  26081528 │     5 │  3197 │    575 │ 198.99 MiB │ 106 │           1 │
208. │ pre_month_B_7_d_p2  │  26081528 │     5 │  3197 │    575 │ 198.99 MiB │ 105 │           1 │
209. │ pre_day_B_8_d_p1    │   1625053 │     2 │   201 │     40 │ 12.40 MiB  │  23 │           1 │
210. │ pre_day_B_8_d_p2    │   1625053 │     2 │   201 │     40 │ 12.40 MiB  │  21 │           1 │
211. │ pre_month_B_8_d_p1  │  21867863 │     3 │  2680 │    521 │ 166.84 MiB │  93 │           1 │
212. │ pre_month_B_8_d_p2  │  21867863 │     3 │  2680 │    521 │ 166.84 MiB │  93 │           1 │
213. │ pre_day_B_9_d_p1    │   1509896 │     2 │   186 │     32 │ 11.52 MiB  │  23 │           1 │
214. │ pre_day_B_9_d_p2    │   1509896 │     2 │   186 │     32 │ 11.52 MiB  │  20 │           1 │
215. │ pre_month_B_9_d_p1  │  16104288 │     1 │  1973 │    398 │ 122.87 MiB │  72 │           1 │
216. │ pre_month_B_9_d_p2  │  16104288 │     1 │  1973 │    398 │ 122.87 MiB │  71 │           1 │
217. │ pre_day_B_10_d_p1   │   1390098 │     7 │   172 │     52 │ 10.61 MiB  │  21 │           1 │
218. │ pre_day_B_10_d_p2   │   1390098 │     7 │   172 │     52 │ 10.61 MiB  │  20 │           1 │
219. │ pre_month_B_10_d_p1 │  16275869 │     1 │  1994 │    389 │ 124.18 MiB │  70 │           1 │
220. │ pre_month_B_10_d_p2 │  16275869 │     1 │  1994 │    389 │ 124.18 MiB │  71 │           1 │
221. │ pre_day_C_11_d_p1   │   1957383 │     1 │   241 │     42 │ 14.93 MiB  │  23 │           1 │
222. │ pre_day_C_11_d_p2   │   1957383 │     1 │   241 │     42 │ 14.93 MiB  │  22 │           1 │
223. │ pre_month_C_11_d_p1 │  25847175 │     5 │  3168 │    588 │ 197.20 MiB │ 107 │           1 │
224. │ pre_month_C_11_d_p2 │  25847175 │     5 │  3168 │    588 │ 197.20 MiB │ 102 │           1 │
225. │ pre_day_C_12_d_p1   │   1625054 │     2 │   201 │     39 │ 12.40 MiB  │  20 │           1 │
226. │ pre_day_C_12_d_p2   │   1625054 │     2 │   201 │     39 │ 12.40 MiB  │  20 │           1 │
227. │ pre_month_C_12_d_p1 │  22097240 │     3 │  2708 │    508 │ 168.59 MiB │  94 │           1 │
228. │ pre_month_C_12_d_p2 │  22097240 │     3 │  2708 │    508 │ 168.59 MiB │  93 │           1 │
229. │ pre_day_C_13_d_p1   │   2418653 │     3 │   297 │     59 │ 18.45 MiB  │  24 │           1 │
230. │ pre_day_C_13_d_p2   │   2418653 │     3 │   297 │     59 │ 18.45 MiB  │  23 │           1 │
231. │ pre_month_C_13_d_p1 │  25487317 │     5 │  3124 │    601 │ 194.45 MiB │ 130 │           1 │
232. │ pre_month_C_13_d_p2 │  25487317 │     5 │  3124 │    601 │ 194.45 MiB │ 100 │           1 │
233. │ pre_day_C_14_d_p1   │   1574989 │     8 │   194 │     28 │ 12.02 MiB  │  21 │           1 │
234. │ pre_day_C_14_d_p2   │   1574989 │     8 │   194 │     28 │ 12.02 MiB  │  22 │           1 │
235. │ pre_month_C_14_d_p1 │  26039095 │     5 │  3191 │    573 │ 198.66 MiB │ 106 │           1 │
236. │ pre_month_C_14_d_p2 │  26039095 │     5 │  3191 │    573 │ 198.66 MiB │ 109 │           1 │
237. │ pre_day_C_15_d_p1   │   1543481 │     7 │   191 │     43 │ 11.78 MiB  │  21 │           1 │
238. │ pre_day_C_15_d_p2   │   1543481 │     7 │   191 │     43 │ 11.78 MiB  │  20 │           1 │
239. │ pre_month_C_15_d_p1 │  16351394 │     1 │  2003 │    381 │ 124.75 MiB │  70 │           1 │
240. │ pre_month_C_15_d_p2 │  16351394 │     1 │  2003 │    381 │ 124.75 MiB │  71 │           1 │
241. │ pre_day_A_1_e_p1    │     65536 │     8 │     8 │      8 │ 3.81 MiB   │   6 │           1 │
242. │ pre_day_A_1_e_p2    │     65536 │     8 │     8 │      8 │ 3.81 MiB   │   6 │           1 │
243. │ pre_month_A_1_e_p1  │     40960 │     4 │     5 │      4 │ 2.38 MiB   │   5 │           1 │
244. │ pre_month_A_1_e_p2  │     40960 │     4 │     5 │      4 │ 2.38 MiB   │   4 │           1 │
245. │ pre_day_A_2_e_p1    │     65536 │     8 │     8 │      8 │ 3.81 MiB   │   6 │           1 │
246. │ pre_day_A_2_e_p2    │     65536 │     8 │     8 │      8 │ 3.81 MiB   │   6 │           1 │
247. │ pre_month_A_2_e_p1  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   5 │           1 │
248. │ pre_month_A_2_e_p2  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   4 │           1 │
249. │ pre_day_A_3_e_p1    │     65536 │     8 │     8 │      8 │ 3.80 MiB   │   6 │           1 │
250. │ pre_day_A_3_e_p2    │     65536 │     8 │     8 │      8 │ 3.80 MiB   │   6 │           1 │
251. │ pre_month_A_3_e_p1  │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   5 │           1 │
252. │ pre_month_A_3_e_p2  │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   4 │           1 │
253. │ pre_day_A_4_e_p1    │     65536 │     8 │     8 │      8 │ 3.80 MiB   │   6 │           1 │
254. │ pre_day_A_4_e_p2    │     65536 │     8 │     8 │      8 │ 3.80 MiB   │   6 │           1 │
255. │ pre_month_A_4_e_p1  │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   5 │           1 │
256. │ pre_month_A_4_e_p2  │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   4 │           1 │
257. │ pre_day_A_5_e_p1    │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   5 │           1 │
258. │ pre_day_A_5_e_p2    │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   6 │           1 │
259. │ pre_month_A_5_e_p1  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   5 │           1 │
260. │ pre_month_A_5_e_p2  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   4 │           1 │
261. │ pre_day_B_6_e_p1    │     65536 │     8 │     8 │      8 │ 3.81 MiB   │   6 │           1 │
262. │ pre_day_B_6_e_p2    │     65536 │     8 │     8 │      8 │ 3.81 MiB   │   6 │           1 │
263. │ pre_month_B_6_e_p1  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   5 │           1 │
264. │ pre_month_B_6_e_p2  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   4 │           1 │
265. │ pre_day_B_7_e_p1    │     65536 │     8 │     8 │      8 │ 3.80 MiB   │   6 │           1 │
266. │ pre_day_B_7_e_p2    │     65536 │     8 │     8 │      8 │ 3.80 MiB   │   6 │           1 │
267. │ pre_month_B_7_e_p1  │     32734 │     4 │     4 │      4 │ 1.90 MiB   │   4 │           1 │
268. │ pre_month_B_7_e_p2  │     32734 │     4 │     4 │      4 │ 1.90 MiB   │   4 │           1 │
269. │ pre_day_B_8_e_p1    │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   5 │           1 │
270. │ pre_day_B_8_e_p2    │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   5 │           1 │
271. │ pre_month_B_8_e_p1  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   4 │           1 │
272. │ pre_month_B_8_e_p2  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   4 │           1 │
273. │ pre_day_B_9_e_p1    │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   6 │           1 │
274. │ pre_day_B_9_e_p2    │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   5 │           1 │
275. │ pre_month_B_9_e_p1  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   6 │           1 │
276. │ pre_month_B_9_e_p2  │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   4 │           1 │
277. │ pre_day_B_10_e_p1   │     40960 │     5 │     5 │      5 │ 2.34 MiB   │   5 │           1 │
278. │ pre_day_B_10_e_p2   │     40960 │     5 │     5 │      5 │ 2.34 MiB   │   5 │           1 │
279. │ pre_month_B_10_e_p1 │     32768 │     4 │     4 │      4 │ 1.47 MiB   │   4 │           1 │
280. │ pre_month_B_10_e_p2 │     32768 │     4 │     4 │      4 │ 1.47 MiB   │   4 │           1 │
281. │ pre_day_C_11_e_p1   │     49152 │     6 │     6 │      6 │ 2.85 MiB   │   5 │           1 │
282. │ pre_day_C_11_e_p2   │     49152 │     6 │     6 │      6 │ 2.85 MiB   │   5 │           1 │
283. │ pre_month_C_11_e_p1 │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   5 │           1 │
284. │ pre_month_C_11_e_p2 │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   4 │           1 │
285. │ pre_day_C_12_e_p1   │     49152 │     6 │     6 │      6 │ 2.85 MiB   │   5 │           1 │
286. │ pre_day_C_12_e_p2   │     49152 │     6 │     6 │      6 │ 2.85 MiB   │   5 │           1 │
287. │ pre_month_C_12_e_p1 │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   5 │           1 │
288. │ pre_month_C_12_e_p2 │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   4 │           1 │
289. │ pre_day_C_13_e_p1   │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   6 │           1 │
290. │ pre_day_C_13_e_p2   │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   5 │           1 │
291. │ pre_month_C_13_e_p1 │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   5 │           1 │
292. │ pre_month_C_13_e_p2 │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   4 │           1 │
293. │ pre_day_C_14_e_p1   │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   6 │           1 │
294. │ pre_day_C_14_e_p2   │     57344 │     7 │     7 │      7 │ 3.33 MiB   │   5 │           1 │
295. │ pre_month_C_14_e_p1 │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   5 │           1 │
296. │ pre_month_C_14_e_p2 │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   4 │           1 │
297. │ pre_day_C_15_e_p1   │     73728 │     9 │     9 │      9 │ 4.28 MiB   │   6 │           1 │
298. │ pre_day_C_15_e_p2   │     73728 │     9 │     9 │      9 │ 4.28 MiB   │   6 │           1 │
299. │ pre_month_C_15_e_p1 │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   5 │           1 │
300. │ pre_month_C_15_e_p2 │     32768 │     4 │     4 │      4 │ 1.90 MiB   │   4 │           1 │
     └─log_comment─────────┴─read_rows─┴─parts─┴─marks─┴─ranges─┴─bytes──────┴──ms─┴─result_rows─┘
```

#### T1 sanity: p1 vs p2 identical rows/marks?
```sql
WITH splitByChar('_', log_comment) AS p SELECT countIf(p[6]='p1') p1, countIf(p[6]='p2') p2, uniqExact(arrayStringConcat(arraySlice(p,1,5),'_')) combos, uniqExact((arrayStringConcat(arraySlice(p,1,5),'_'), read_rows, ProfileEvents['SelectedMarks'])) combos_x_metrics FROM system.query_log WHERE type='QueryFinish' AND log_comment LIKE 'pre\_%' FORMAT PrettyCompactMonoBlock
```
```
   ┌──p1─┬──p2─┬─combos─┬─combos_x_metrics─┐
1. │ 150 │ 150 │    150 │              150 │
   └─────┴─────┴────────┴──────────────────┘
```

#### optimize progress
```sql
SELECT table, elapsed, progress, formatReadableSize(total_size_bytes_compressed) sz, num_parts FROM system.merges FORMAT PrettyCompactMonoBlock; SELECT formatReadableSize(free_space) FROM system.disks
```
```
   ┌─table──────┬─────elapsed─┬───────────progress─┬─sz─────────┬─num_parts─┐
1. │ trades_day │ 5.119821112 │ 0.7383948466228586 │ 239.08 MiB │         7 │
   └────────────┴─────────────┴────────────────────┴────────────┴───────────┘
13.70 GiB
```

#### OPTIMIZE bench.trades_day FINAL
```sql
OPTIMIZE TABLE bench.trades_day FINAL SETTINGS max_execution_time=0
```
```

```

OPTIMIZE bench.trades_day FINAL finished 2026-09-30T15:09:42Z

OPTIMIZE bench.trades_month FINAL started 2026-09-30T15:09:42Z

#### OPTIMIZE bench.trades_month FINAL
```sql
OPTIMIZE TABLE bench.trades_month FINAL SETTINGS max_execution_time=0
```
```

```

OPTIMIZE bench.trades_month FINAL finished 2026-09-30T15:10:51Z

#### parts per partition AFTER OPTIMIZE
```sql
SELECT table, partition, count() parts, sum(rows) rows, formatReadableSize(sum(bytes_on_disk)) disk, sum(marks) marks FROM system.parts WHERE database='bench' AND table LIKE 'trades_%' AND active GROUP BY table, partition ORDER BY table, partition FORMAT PrettyCompactMonoBlock
```
```
    ┌─table────────┬─partition─┬─parts─┬─────rows─┬─disk───────┬─marks─┐
 1. │ trades_day   │ 20260907  │     1 │   768009 │ 74.09 MiB  │    96 │
 2. │ trades_day   │ 20260908  │     1 │  1977889 │ 194.85 MiB │   248 │
 3. │ trades_day   │ 20260909  │     1 │  2000498 │ 192.55 MiB │   252 │
 4. │ trades_day   │ 20260910  │     1 │  2517651 │ 239.29 MiB │   316 │
 5. │ trades_day   │ 20260911  │     1 │  2369520 │ 220.72 MiB │   292 │
 6. │ trades_day   │ 20260912  │     1 │  2177364 │ 208.52 MiB │   275 │
 7. │ trades_day   │ 20260913  │     1 │  2542976 │ 240.27 MiB │   314 │
 8. │ trades_day   │ 20260914  │     1 │  2371939 │ 224.42 MiB │   299 │
 9. │ trades_day   │ 20260915  │     1 │  2266756 │ 215.76 MiB │   284 │
10. │ trades_day   │ 20260916  │     1 │  2118509 │ 208.89 MiB │   267 │
11. │ trades_day   │ 20260917  │     1 │  1190615 │ 115.90 MiB │   152 │
12. │ trades_day   │ 20260918  │     1 │   665428 │ 76.59 MiB  │    83 │
13. │ trades_day   │ 20260919  │     1 │  2896056 │ 316.11 MiB │   356 │
14. │ trades_day   │ 20260920  │     1 │  3123962 │ 336.02 MiB │   386 │
15. │ trades_day   │ 20260921  │     1 │  2224450 │ 229.45 MiB │   274 │
16. │ trades_day   │ 20260922  │     1 │  2671748 │ 287.92 MiB │   330 │
17. │ trades_day   │ 20260923  │     1 │  2521231 │ 262.78 MiB │   311 │
18. │ trades_day   │ 20260924  │     1 │  2536770 │ 282.59 MiB │   313 │
19. │ trades_day   │ 20260925  │     1 │  1125356 │ 123.07 MiB │   140 │
20. │ trades_month │ 202609    │     1 │ 40066727 │ 3.95 GiB   │  4906 │
    └──────────────┴───────────┴───────┴──────────┴────────────┴───────┘
```

#### table totals AFTER OPTIMIZE (compression: month vs day)
```sql
SELECT table, count() parts, sum(rows) rows, formatReadableSize(sum(bytes_on_disk)) disk, formatReadableSize(sum(data_compressed_bytes)) data_c, formatReadableSize(sum(data_uncompressed_bytes)) data_u, round(sum(data_uncompressed_bytes)/sum(data_compressed_bytes),3) ratio, sum(marks) marks, formatReadableSize(sum(primary_key_bytes_in_memory)) pk_mem FROM system.parts WHERE database='bench' AND table LIKE 'trades_%' AND active GROUP BY table FORMAT PrettyCompactMonoBlock
```
```
   ┌─table────────┬─parts─┬─────rows─┬─disk─────┬─data_c───┬─data_u────┬─ratio─┬─marks─┬─pk_mem─────┐
1. │ trades_month │     1 │ 40066727 │ 3.95 GiB │ 3.94 GiB │ 12.03 GiB │  3.05 │  4906 │ 291.43 KiB │
2. │ trades_day   │    19 │ 40066727 │ 3.95 GiB │ 3.95 GiB │ 11.93 GiB │ 3.022 │  4988 │ 296.30 KiB │
   └──────────────┴───────┴──────────┴──────────┴──────────┴───────────┴───────┴───────┴────────────┘
```

#### per-column compressed size AFTER OPTIMIZE (top 8 columns)
```sql
SELECT table, column, formatReadableSize(sum(column_data_compressed_bytes)) c, formatReadableSize(sum(column_data_uncompressed_bytes)) u FROM system.parts_columns WHERE database='bench' AND table LIKE 'trades_%' AND active GROUP BY table, column ORDER BY column, table LIMIT 16 BY column FORMAT PrettyCompactMonoBlock
```
```
    ┌─table────────┬─column────────────────────┬─c──────────┬─u──────────┐
 1. │ trades_day   │ block_time                │ 21.73 MiB  │ 305.68 MiB │
 2. │ trades_month │ block_time                │ 21.80 MiB  │ 305.68 MiB │
 3. │ trades_day   │ buyback_fee_lamports      │ 17.72 MiB  │ 271.95 MiB │
 4. │ trades_month │ buyback_fee_lamports      │ 17.85 MiB  │ 305.68 MiB │
 5. │ trades_day   │ counted_tip_lamports      │ 7.63 MiB   │ 135.57 MiB │
 6. │ trades_month │ counted_tip_lamports      │ 5.65 MiB   │ 13.91 MiB  │
 7. │ trades_day   │ creator                   │ 5.38 MiB   │ 275.28 MiB │
 8. │ trades_month │ creator                   │ 4.54 MiB   │ 275.28 MiB │
 9. │ trades_day   │ creator_fee_lamports      │ 44.27 MiB  │ 305.68 MiB │
10. │ trades_month │ creator_fee_lamports      │ 44.22 MiB  │ 305.68 MiB │
11. │ trades_day   │ event_index               │ 4.89 MiB   │ 152.84 MiB │
12. │ trades_month │ event_index               │ 4.81 MiB   │ 152.84 MiB │
13. │ trades_day   │ fee_lamports              │ 100.49 MiB │ 305.68 MiB │
14. │ trades_month │ fee_lamports              │ 100.49 MiB │ 305.68 MiB │
15. │ trades_day   │ ingest_time               │ 2.60 MiB   │ 305.68 MiB │
16. │ trades_month │ ingest_time               │ 2.64 MiB   │ 305.68 MiB │
17. │ trades_day   │ is_mayhem                 │ 144.96 KiB │ 4.24 MiB   │
18. │ trades_month │ is_mayhem                 │ 135.64 KiB │ 3.72 MiB   │
19. │ trades_day   │ ix_name                   │ 13.99 MiB  │ 38.33 MiB  │
20. │ trades_month │ ix_name                   │ 13.95 MiB  │ 38.36 MiB  │
21. │ trades_day   │ mint                      │ 13.21 MiB  │ 1.67 GiB   │
22. │ trades_month │ mint                      │ 11.07 MiB  │ 1.67 GiB   │
23. │ trades_day   │ network_fee_lamports      │ 21.50 MiB  │ 135.57 MiB │
24. │ trades_month │ network_fee_lamports      │ 22.53 MiB  │ 305.68 MiB │
25. │ trades_day   │ pool                      │ 4.21 MiB   │ 544.09 MiB │
26. │ trades_month │ pool                      │ 3.99 MiB   │ 565.96 MiB │
27. │ trades_day   │ real_sol_reserves         │ 248.74 MiB │ 305.68 MiB │
28. │ trades_month │ real_sol_reserves         │ 250.24 MiB │ 305.68 MiB │
29. │ trades_day   │ real_token_reserves       │ 232.01 MiB │ 305.68 MiB │
30. │ trades_month │ real_token_reserves       │ 233.15 MiB │ 305.68 MiB │
31. │ trades_day   │ router_fee_gross_lamports │ 4.37 MiB   │ 12.19 MiB  │
32. │ trades_month │ router_fee_gross_lamports │ 4.32 MiB   │ 7.70 MiB   │
33. │ trades_day   │ side                      │ 13.86 MiB  │ 38.33 MiB  │
34. │ trades_month │ side                      │ 13.84 MiB  │ 38.36 MiB  │
35. │ trades_day   │ signature                 │ 2.23 GiB   │ 3.31 GiB   │
36. │ trades_month │ signature                 │ 2.23 GiB   │ 3.31 GiB   │
37. │ trades_day   │ slot                      │ 99.16 MiB  │ 305.68 MiB │
38. │ trades_month │ slot                      │ 99.39 MiB  │ 305.68 MiB │
39. │ trades_day   │ sol_amount_lamports       │ 209.61 MiB │ 305.68 MiB │
40. │ trades_month │ sol_amount_lamports       │ 209.89 MiB │ 305.68 MiB │
41. │ trades_day   │ token_amount_raw          │ 250.53 MiB │ 305.68 MiB │
42. │ trades_month │ token_amount_raw          │ 251.36 MiB │ 305.68 MiB │
43. │ trades_day   │ token_decimals            │ 1.82 MiB   │ 38.21 MiB  │
44. │ trades_month │ token_decimals            │ 1.84 MiB   │ 38.21 MiB  │
45. │ trades_day   │ token_decimals_authority  │ 14.97 KiB  │ 69.56 KiB  │
46. │ trades_month │ token_decimals_authority  │ 26.33 KiB  │ 83.58 KiB  │
47. │ trades_day   │ token_decimals_known      │ 14.97 KiB  │ 69.56 KiB  │
48. │ trades_month │ token_decimals_known      │ 26.33 KiB  │ 83.58 KiB  │
49. │ trades_day   │ token_decimals_source     │ 215.73 KiB │ 38.33 MiB  │
50. │ trades_month │ token_decimals_source     │ 248.06 KiB │ 38.36 MiB  │
51. │ trades_day   │ trader                    │ 290.74 MiB │ 1.68 GiB   │
52. │ trades_month │ trader                    │ 286.17 MiB │ 1.68 GiB   │
53. │ trades_day   │ venue                     │ 747.01 KiB │ 38.33 MiB  │
54. │ trades_month │ venue                     │ 752.55 KiB │ 38.36 MiB  │
55. │ trades_day   │ virtual_sol_reserves      │ 96.32 MiB  │ 305.68 MiB │
56. │ trades_month │ virtual_sol_reserves      │ 97.01 MiB  │ 305.68 MiB │
57. │ trades_day   │ virtual_token_reserves    │ 48.78 MiB  │ 305.68 MiB │
58. │ trades_month │ virtual_token_reserves    │ 48.74 MiB  │ 305.68 MiB │
59. │ trades_day   │ writer_epoch              │ 3.75 MiB   │ 305.68 MiB │
60. │ trades_month │ writer_epoch              │ 4.07 MiB   │ 305.68 MiB │
    └─table────────┴─column────────────────────┴─c──────────┴─u──────────┘
```

### T1 POST-OPTIMIZE pass (day: 19 parts = 1/partition; month: 1 part) started 2026-09-30T15:11:28Z

#### T1 POST-OPTIMIZE: per shape, day vs month (median/max over 15 mints, pass p2)
```sql
WITH splitByChar('_', log_comment) AS p
SELECT p[1] pass, p[5] shape, p[2] tbl,
       count() n,
       quantileExact(0.5)(read_rows) rows_med, max(read_rows) rows_max,
       quantileExact(0.5)(ProfileEvents['SelectedMarks']) marks_med, max(ProfileEvents['SelectedMarks']) marks_max,
       quantileExact(0.5)(ProfileEvents['SelectedParts']) parts_med, max(ProfileEvents['SelectedParts']) parts_max,
       quantileExact(0.5)(ProfileEvents['SelectedRanges']) ranges_med,
       formatReadableSize(quantileExact(0.5)(read_bytes)) bytes_med, formatReadableSize(max(read_bytes)) bytes_max,
       quantileExact(0.5)(query_duration_ms) ms_med, max(query_duration_ms) ms_max
FROM system.query_log
WHERE type='QueryFinish' AND log_comment LIKE 'post\_%' AND p[6]='p2'
GROUP BY pass, shape, tbl ORDER BY shape, tbl FORMAT PrettyCompactMonoBlock
```
```
    ┌─pass─┬─shape─┬─tbl───┬──n─┬─rows_med─┬─rows_max─┬─marks_med─┬─marks_max─┬─parts_med─┬─parts_max─┬─ranges_med─┬─bytes_med──┬─bytes_max──┬─ms_med─┬─ms_max─┐
 1. │ post │ a     │ day   │ 15 │   155648 │   163840 │        19 │        20 │        19 │        19 │         19 │ 7.86 MiB   │ 8.28 MiB   │      7 │      7 │
 2. │ post │ a     │ month │ 15 │     8192 │    16384 │         1 │         2 │         1 │         1 │          1 │ 424.00 KiB │ 847.65 KiB │      3 │      3 │
 3. │ post │ b     │ day   │ 15 │    81920 │   114688 │        10 │        14 │        10 │        14 │         10 │ 4.48 MiB   │ 6.67 MiB   │      7 │      9 │
 4. │ post │ b     │ month │ 15 │     8192 │    16384 │         1 │         2 │         1 │         1 │          1 │ 488.00 KiB │ 975.65 KiB │      3 │      3 │
 5. │ post │ c     │ day   │ 15 │   155648 │   155648 │        19 │        20 │        19 │        19 │         19 │ 9.69 MiB   │ 20.30 MiB  │     10 │     20 │
 6. │ post │ c     │ month │ 15 │     8192 │     8192 │         1 │         2 │         1 │         1 │          1 │ 1.23 MiB   │ 1.23 MiB   │      3 │      4 │
 7. │ post │ d     │ day   │ 15 │  1542836 │  2875928 │       191 │       353 │         1 │         2 │         35 │ 11.77 MiB  │ 21.94 MiB  │     14 │     20 │
 8. │ post │ d     │ month │ 15 │ 25764679 │ 26182857 │      3155 │      3206 │         1 │         1 │        581 │ 196.57 MiB │ 199.76 MiB │    104 │    110 │
 9. │ post │ e     │ day   │ 15 │    16384 │    16384 │         2 │         2 │         2 │         2 │          2 │ 975.88 KiB │ 976.00 KiB │      3 │      7 │
10. │ post │ e     │ month │ 15 │     8192 │    16384 │         1 │         2 │         1 │         1 │          1 │ 487.99 KiB │ 975.65 KiB │      3 │      3 │
    └──────┴───────┴───────┴────┴──────────┴──────────┴───────────┴───────────┴───────────┴───────────┴────────────┴────────────┴────────────┴────────┴────────┘
```

#### T1 POST-OPTIMIZE: per shape x tier
```sql
WITH splitByChar('_', log_comment) AS p
SELECT p[1] pass, p[5] shape, p[3] tier, p[2] tbl, count() n,
       quantileExact(0.5)(read_rows) rows_med, max(read_rows) rows_max,
       quantileExact(0.5)(ProfileEvents['SelectedMarks']) marks_med, max(ProfileEvents['SelectedMarks']) marks_max,
       quantileExact(0.5)(ProfileEvents['SelectedParts']) parts_med, max(ProfileEvents['SelectedParts']) parts_max,
       quantileExact(0.5)(query_duration_ms) ms_med, max(query_duration_ms) ms_max
FROM system.query_log
WHERE type='QueryFinish' AND log_comment LIKE 'post\_%' AND p[6]='p2'
GROUP BY pass, shape, tier, tbl ORDER BY shape, tier, tbl FORMAT PrettyCompactMonoBlock
```
```
    ┌─pass─┬─shape─┬─tier─┬─tbl───┬─n─┬─rows_med─┬─rows_max─┬─marks_med─┬─marks_max─┬─parts_med─┬─parts_max─┬─ms_med─┬─ms_max─┐
 1. │ post │ a     │ A    │ day   │ 5 │   155648 │   155648 │        19 │        19 │        19 │        19 │      7 │      7 │
 2. │ post │ a     │ A    │ month │ 5 │     8192 │    16384 │         1 │         2 │         1 │         1 │      3 │      3 │
 3. │ post │ a     │ B    │ day   │ 5 │   155648 │   163840 │        19 │        20 │        19 │        19 │      7 │      7 │
 4. │ post │ a     │ B    │ month │ 5 │     8191 │     8192 │         1 │         1 │         1 │         1 │      3 │      3 │
 5. │ post │ a     │ C    │ day   │ 5 │   155648 │   163840 │        19 │        20 │        19 │        19 │      7 │      7 │
 6. │ post │ a     │ C    │ month │ 5 │     8192 │     8192 │         1 │         1 │         1 │         1 │      3 │      3 │
 7. │ post │ b     │ A    │ day   │ 5 │    73728 │    81920 │         9 │        10 │         9 │        10 │      7 │      8 │
 8. │ post │ b     │ A    │ month │ 5 │     8192 │    16384 │         1 │         2 │         1 │         1 │      3 │      3 │
 9. │ post │ b     │ B    │ day   │ 5 │    90112 │   114688 │        11 │        14 │        11 │        14 │      7 │      9 │
10. │ post │ b     │ B    │ month │ 5 │     8191 │     8192 │         1 │         1 │         1 │         1 │      3 │      3 │
11. │ post │ b     │ C    │ day   │ 5 │    81920 │   114688 │        10 │        14 │        10 │        14 │      7 │      8 │
12. │ post │ b     │ C    │ month │ 5 │     8192 │     8192 │         1 │         1 │         1 │         1 │      3 │      3 │
13. │ post │ c     │ A    │ day   │ 5 │   155648 │   155648 │        19 │        19 │        19 │        19 │     18 │     20 │
14. │ post │ c     │ A    │ month │ 5 │     8192 │     8192 │         1 │         2 │         1 │         1 │      3 │      3 │
15. │ post │ c     │ B    │ day   │ 5 │   155648 │   155648 │        19 │        20 │        19 │        19 │     10 │     12 │
16. │ post │ c     │ B    │ month │ 5 │     8191 │     8192 │         1 │         1 │         1 │         1 │      3 │      3 │
17. │ post │ c     │ C    │ day   │ 5 │   155648 │   155648 │        19 │        20 │        19 │        19 │      8 │      9 │
18. │ post │ c     │ C    │ month │ 5 │     8192 │     8192 │         1 │         1 │         1 │         1 │      3 │      4 │
19. │ post │ d     │ A    │ day   │ 5 │   489224 │   546568 │        60 │        67 │         1 │         1 │     10 │     10 │
20. │ post │ d     │ A    │ month │ 5 │  4087644 │ 14310231 │       500 │      1751 │         1 │         1 │     36 │     76 │
21. │ post │ d     │ B    │ day   │ 5 │  1584276 │  2046980 │       196 │       251 │         1 │         1 │     15 │     17 │
22. │ post │ d     │ B    │ month │ 5 │ 25952364 │ 26182857 │      3178 │      3206 │         1 │         1 │    107 │    110 │
23. │ post │ d     │ C    │ day   │ 5 │  1625054 │  2875928 │       201 │       353 │         1 │         2 │     14 │     20 │
24. │ post │ d     │ C    │ month │ 5 │ 26042475 │ 26157252 │      3189 │      3203 │         1 │         1 │    104 │    108 │
25. │ post │ e     │ A    │ day   │ 5 │    16384 │    16384 │         2 │         2 │         2 │         2 │      3 │      3 │
26. │ post │ e     │ A    │ month │ 5 │     8192 │    16384 │         1 │         2 │         1 │         1 │      3 │      3 │
27. │ post │ e     │ B    │ day   │ 5 │    16384 │    16384 │         2 │         2 │         2 │         2 │      4 │      7 │
28. │ post │ e     │ B    │ month │ 5 │     8191 │     8192 │         1 │         1 │         1 │         1 │      3 │      3 │
29. │ post │ e     │ C    │ day   │ 5 │    16384 │    16384 │         2 │         2 │         2 │         2 │      3 │      3 │
30. │ post │ e     │ C    │ month │ 5 │     8192 │     8192 │         1 │         1 │         1 │         1 │      3 │      3 │
    └──────┴───────┴──────┴───────┴───┴──────────┴──────────┴───────────┴───────────┴───────────┴───────────┴────────┴────────┘
```

#### T1 POST-OPTIMIZE: raw per query (both passes)
```sql
WITH splitByChar('_', log_comment) AS p
SELECT log_comment, read_rows, ProfileEvents['SelectedParts'] parts, ProfileEvents['SelectedMarks'] marks, ProfileEvents['SelectedRanges'] ranges, formatReadableSize(read_bytes) bytes, query_duration_ms ms, result_rows
FROM system.query_log WHERE type='QueryFinish' AND log_comment LIKE 'post\_%' ORDER BY p[5], p[3], toUInt32(p[4]), p[2], p[6] FORMAT PrettyCompactMonoBlock
```
```
     ┌─log_comment──────────┬─read_rows─┬─parts─┬─marks─┬─ranges─┬─bytes──────┬──ms─┬─result_rows─┐
  1. │ post_day_A_1_a_p1    │    155648 │    19 │    19 │     19 │ 7.87 MiB   │  34 │           1 │
  2. │ post_day_A_1_a_p2    │    155648 │    19 │    19 │     19 │ 7.87 MiB   │   7 │           1 │
  3. │ post_month_A_1_a_p1  │     16384 │     1 │     2 │      1 │ 847.65 KiB │   3 │           1 │
  4. │ post_month_A_1_a_p2  │     16384 │     1 │     2 │      1 │ 847.65 KiB │   3 │           1 │
  5. │ post_day_A_2_a_p1    │    155006 │    19 │    19 │     19 │ 7.83 MiB   │  11 │           1 │
  6. │ post_day_A_2_a_p2    │    155006 │    19 │    19 │     19 │ 7.83 MiB   │   7 │           1 │
  7. │ post_month_A_2_a_p1  │      8192 │     1 │     1 │      1 │ 424.00 KiB │   2 │           1 │
  8. │ post_month_A_2_a_p2  │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
  9. │ post_day_A_3_a_p1    │    155648 │    19 │    19 │     19 │ 7.86 MiB   │  11 │           1 │
 10. │ post_day_A_3_a_p2    │    155648 │    19 │    19 │     19 │ 7.86 MiB   │   7 │           1 │
 11. │ post_month_A_3_a_p1  │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 12. │ post_month_A_3_a_p2  │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 13. │ post_day_A_4_a_p1    │    155648 │    19 │    19 │     19 │ 7.86 MiB   │  10 │           1 │
 14. │ post_day_A_4_a_p2    │    155648 │    19 │    19 │     19 │ 7.86 MiB   │   7 │           1 │
 15. │ post_month_A_4_a_p1  │      8192 │     1 │     1 │      1 │ 423.76 KiB │   3 │           1 │
 16. │ post_month_A_4_a_p2  │      8192 │     1 │     1 │      1 │ 423.76 KiB │   2 │           1 │
 17. │ post_day_A_5_a_p1    │    155487 │    19 │    19 │     19 │ 7.85 MiB   │  11 │           1 │
 18. │ post_day_A_5_a_p2    │    155487 │    19 │    19 │     19 │ 7.85 MiB   │   7 │           1 │
 19. │ post_month_A_5_a_p1  │      8192 │     1 │     1 │      1 │ 423.14 KiB │   3 │           1 │
 20. │ post_month_A_5_a_p2  │      8192 │     1 │     1 │      1 │ 423.14 KiB │   3 │           1 │
 21. │ post_day_B_6_a_p1    │    155648 │    19 │    19 │     19 │ 7.86 MiB   │  11 │           1 │
 22. │ post_day_B_6_a_p2    │    155648 │    19 │    19 │     19 │ 7.86 MiB   │   7 │           1 │
 23. │ post_month_B_6_a_p1  │      8187 │     1 │     1 │      1 │ 423.73 KiB │   3 │           1 │
 24. │ post_month_B_6_a_p2  │      8187 │     1 │     1 │      1 │ 423.73 KiB │   3 │           1 │
 25. │ post_day_B_7_a_p1    │    155648 │    19 │    19 │     19 │ 7.86 MiB   │  11 │           1 │
 26. │ post_day_B_7_a_p2    │    155648 │    19 │    19 │     19 │ 7.86 MiB   │   6 │           1 │
 27. │ post_month_B_7_a_p1  │      8182 │     1 │     1 │      1 │ 423.48 KiB │   3 │           1 │
 28. │ post_month_B_7_a_p2  │      8182 │     1 │     1 │      1 │ 423.48 KiB │   3 │           1 │
 29. │ post_day_B_8_a_p1    │    155648 │    19 │    19 │     19 │ 7.87 MiB   │  11 │           1 │
 30. │ post_day_B_8_a_p2    │    155648 │    19 │    19 │     19 │ 7.87 MiB   │   7 │           1 │
 31. │ post_month_B_8_a_p1  │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 32. │ post_month_B_8_a_p2  │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 33. │ post_day_B_9_a_p1    │    163840 │    19 │    20 │     19 │ 8.28 MiB   │  11 │           1 │
 34. │ post_day_B_9_a_p2    │    163840 │    19 │    20 │     19 │ 8.28 MiB   │   7 │           1 │
 35. │ post_month_B_9_a_p1  │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 36. │ post_month_B_9_a_p2  │      8192 │     1 │     1 │      1 │ 424.00 KiB │   2 │           1 │
 37. │ post_day_B_10_a_p1   │    153261 │    19 │    19 │     19 │ 7.60 MiB   │  22 │           1 │
 38. │ post_day_B_10_a_p2   │    153261 │    19 │    19 │     19 │ 7.60 MiB   │   7 │           1 │
 39. │ post_month_B_10_a_p1 │      8191 │     1 │     1 │      1 │ 415.95 KiB │   3 │           1 │
 40. │ post_month_B_10_a_p2 │      8191 │     1 │     1 │      1 │ 415.95 KiB │   2 │           1 │
 41. │ post_day_C_11_a_p1   │    163840 │    19 │    20 │     19 │ 8.27 MiB   │  10 │           1 │
 42. │ post_day_C_11_a_p2   │    163840 │    19 │    20 │     19 │ 8.27 MiB   │   7 │           1 │
 43. │ post_month_C_11_a_p1 │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 44. │ post_month_C_11_a_p2 │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 45. │ post_day_C_12_a_p1   │    155647 │    19 │    19 │     19 │ 7.86 MiB   │  25 │           1 │
 46. │ post_day_C_12_a_p2   │    155647 │    19 │    19 │     19 │ 7.86 MiB   │   6 │           1 │
 47. │ post_month_C_12_a_p1 │      8192 │     1 │     1 │      1 │ 423.99 KiB │   3 │           1 │
 48. │ post_month_C_12_a_p2 │      8192 │     1 │     1 │      1 │ 423.99 KiB │   3 │           1 │
 49. │ post_day_C_13_a_p1   │    163840 │    19 │    20 │     19 │ 8.28 MiB   │  11 │           1 │
 50. │ post_day_C_13_a_p2   │    163840 │    19 │    20 │     19 │ 8.28 MiB   │   7 │           1 │
 51. │ post_month_C_13_a_p1 │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 52. │ post_month_C_13_a_p2 │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 53. │ post_day_C_14_a_p1   │    155648 │    19 │    19 │     19 │ 7.87 MiB   │  23 │           1 │
 54. │ post_day_C_14_a_p2   │    155648 │    19 │    19 │     19 │ 7.87 MiB   │   6 │           1 │
 55. │ post_month_C_14_a_p1 │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 56. │ post_month_C_14_a_p2 │      8192 │     1 │     1 │      1 │ 424.00 KiB │   3 │           1 │
 57. │ post_day_C_15_a_p1   │    155648 │    19 │    19 │     19 │ 7.86 MiB   │  11 │           1 │
 58. │ post_day_C_15_a_p2   │    155648 │    19 │    19 │     19 │ 7.86 MiB   │   7 │           1 │
 59. │ post_month_C_15_a_p1 │      8192 │     1 │     1 │      1 │ 423.79 KiB │   3 │           1 │
 60. │ post_month_C_15_a_p2 │      8192 │     1 │     1 │      1 │ 423.79 KiB │   3 │           1 │
 61. │ post_day_A_1_b_p1    │     73728 │     9 │     9 │      9 │ 4.29 MiB   │  40 │           1 │
 62. │ post_day_A_1_b_p2    │     73728 │     9 │     9 │      9 │ 4.29 MiB   │   7 │           1 │
 63. │ post_month_A_1_b_p1  │     16384 │     1 │     2 │      1 │ 975.65 KiB │   3 │           1 │
 64. │ post_month_A_1_b_p2  │     16384 │     1 │     2 │      1 │ 975.65 KiB │   3 │           1 │
 65. │ post_day_A_2_b_p1    │     73086 │     9 │     9 │      9 │ 4.25 MiB   │  10 │           1 │
 66. │ post_day_A_2_b_p2    │     73086 │     9 │     9 │      9 │ 4.25 MiB   │   7 │           1 │
 67. │ post_month_A_2_b_p1  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
 68. │ post_month_A_2_b_p2  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
 69. │ post_day_A_3_b_p1    │     81920 │    10 │    10 │     10 │ 4.48 MiB   │  10 │           1 │
 70. │ post_day_A_3_b_p2    │     81920 │    10 │    10 │     10 │ 4.48 MiB   │   8 │           1 │
 71. │ post_month_A_3_b_p1  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
 72. │ post_month_A_3_b_p2  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
 73. │ post_day_A_4_b_p1    │     81920 │    10 │    10 │     10 │ 4.77 MiB   │  10 │           1 │
 74. │ post_day_A_4_b_p2    │     81920 │    10 │    10 │     10 │ 4.77 MiB   │   7 │           1 │
 75. │ post_month_A_4_b_p1  │      8192 │     1 │     1 │      1 │ 487.76 KiB │   3 │           1 │
 76. │ post_month_A_4_b_p2  │      8192 │     1 │     1 │      1 │ 487.76 KiB │   3 │           1 │
 77. │ post_day_A_5_b_p1    │     73567 │     9 │     9 │      9 │ 4.28 MiB   │   9 │           1 │
 78. │ post_day_A_5_b_p2    │     73567 │     9 │     9 │      9 │ 4.28 MiB   │   7 │           1 │
 79. │ post_month_A_5_b_p1  │      8192 │     1 │     1 │      1 │ 487.14 KiB │   3 │           1 │
 80. │ post_month_A_5_b_p2  │      8192 │     1 │     1 │      1 │ 487.14 KiB │   3 │           1 │
 81. │ post_day_B_6_b_p1    │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   7 │           1 │
 82. │ post_day_B_6_b_p2    │     32768 │     4 │     4 │      4 │ 1.91 MiB   │   6 │           1 │
 83. │ post_month_B_6_b_p1  │      8187 │     1 │     1 │      1 │ 487.69 KiB │   3 │           1 │
 84. │ post_month_B_6_b_p2  │      8187 │     1 │     1 │      1 │ 487.69 KiB │   3 │           1 │
 85. │ post_day_B_7_b_p1    │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   8 │           1 │
 86. │ post_day_B_7_b_p2    │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   6 │           1 │
 87. │ post_month_B_7_b_p1  │      8182 │     1 │     1 │      1 │ 487.40 KiB │   3 │           1 │
 88. │ post_month_B_7_b_p2  │      8182 │     1 │     1 │      1 │ 487.40 KiB │   3 │           1 │
 89. │ post_day_B_8_b_p1    │     90112 │    11 │    11 │     11 │ 5.24 MiB   │  10 │           1 │
 90. │ post_day_B_8_b_p2    │     90112 │    11 │    11 │     11 │ 5.24 MiB   │   7 │           1 │
 91. │ post_month_B_8_b_p1  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
 92. │ post_month_B_8_b_p2  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
 93. │ post_day_B_9_b_p1    │    114688 │    14 │    14 │     14 │ 6.67 MiB   │  11 │           1 │
 94. │ post_day_B_9_b_p2    │    114688 │    14 │    14 │     14 │ 6.67 MiB   │   9 │           1 │
 95. │ post_month_B_9_b_p1  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   5 │           1 │
 96. │ post_month_B_9_b_p2  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
 97. │ post_day_B_10_b_p1   │     96816 │    12 │    12 │     12 │ 5.54 MiB   │  10 │           1 │
 98. │ post_day_B_10_b_p2   │     96816 │    12 │    12 │     12 │ 5.54 MiB   │   8 │           1 │
 99. │ post_month_B_10_b_p1 │      8191 │     1 │     1 │      1 │ 479.94 KiB │   3 │           1 │
100. │ post_month_B_10_b_p2 │      8191 │     1 │     1 │      1 │ 479.94 KiB │   3 │           1 │
101. │ post_day_C_11_b_p1   │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   8 │           1 │
102. │ post_day_C_11_b_p2   │     49152 │     6 │     6 │      6 │ 2.86 MiB   │   6 │           1 │
103. │ post_month_C_11_b_p1 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
104. │ post_month_C_11_b_p2 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
105. │ post_day_C_12_b_p1   │     98303 │    12 │    12 │     12 │ 5.72 MiB   │  11 │           1 │
106. │ post_day_C_12_b_p2   │     98303 │    12 │    12 │     12 │ 5.72 MiB   │   8 │           1 │
107. │ post_month_C_12_b_p1 │      8192 │     1 │     1 │      1 │ 487.99 KiB │   3 │           1 │
108. │ post_month_C_12_b_p2 │      8192 │     1 │     1 │      1 │ 487.99 KiB │   3 │           1 │
109. │ post_day_C_13_b_p1   │     57344 │     6 │     7 │      6 │ 3.33 MiB   │   8 │           1 │
110. │ post_day_C_13_b_p2   │     57344 │     6 │     7 │      6 │ 3.33 MiB   │   6 │           1 │
111. │ post_month_C_13_b_p1 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
112. │ post_month_C_13_b_p2 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
113. │ post_day_C_14_b_p1   │     81920 │    10 │    10 │     10 │ 4.77 MiB   │  12 │           1 │
114. │ post_day_C_14_b_p2   │     81920 │    10 │    10 │     10 │ 4.77 MiB   │   7 │           1 │
115. │ post_month_C_14_b_p1 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
116. │ post_month_C_14_b_p2 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
117. │ post_day_C_15_b_p1   │    114688 │    14 │    14 │     14 │ 6.67 MiB   │  10 │           1 │
118. │ post_day_C_15_b_p2   │    114688 │    14 │    14 │     14 │ 6.67 MiB   │   8 │           1 │
119. │ post_month_C_15_b_p1 │      8192 │     1 │     1 │      1 │ 487.79 KiB │   3 │           1 │
120. │ post_month_C_15_b_p2 │      8192 │     1 │     1 │      1 │ 487.79 KiB │   3 │           1 │
121. │ post_day_A_1_c_p1    │    155648 │    19 │    19 │     19 │ 17.12 MiB  │ 153 │          50 │
122. │ post_day_A_1_c_p2    │    155648 │    19 │    19 │     19 │ 17.12 MiB  │  19 │          50 │
123. │ post_month_A_1_c_p1  │      8192 │     1 │     2 │      1 │ 562.34 KiB │   3 │          50 │
124. │ post_month_A_1_c_p2  │      8192 │     1 │     2 │      1 │ 562.34 KiB │   3 │          50 │
125. │ post_day_A_2_c_p1    │    155006 │    19 │    19 │     19 │ 20.30 MiB  │  54 │          50 │
126. │ post_day_A_2_c_p2    │    155006 │    19 │    19 │     19 │ 20.30 MiB  │  18 │          50 │
127. │ post_month_A_2_c_p1  │      8192 │     1 │     1 │      1 │ 467.91 KiB │   3 │          50 │
128. │ post_month_A_2_c_p2  │      8192 │     1 │     1 │      1 │ 467.91 KiB │   2 │          50 │
129. │ post_day_A_3_c_p1    │    155648 │    19 │    19 │     19 │ 14.13 MiB  │  67 │          50 │
130. │ post_day_A_3_c_p2    │    155648 │    19 │    19 │     19 │ 14.13 MiB  │  17 │          50 │
131. │ post_month_A_3_c_p1  │      8192 │     1 │     1 │      1 │ 609.88 KiB │   6 │          50 │
132. │ post_month_A_3_c_p2  │      8192 │     1 │     1 │      1 │ 609.88 KiB │   3 │          50 │
133. │ post_day_A_4_c_p1    │    155648 │    19 │    19 │     19 │ 15.47 MiB  │  63 │          50 │
134. │ post_day_A_4_c_p2    │    155648 │    19 │    19 │     19 │ 15.47 MiB  │  16 │          50 │
135. │ post_month_A_4_c_p1  │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   6 │          50 │
136. │ post_month_A_4_c_p2  │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
137. │ post_day_A_5_c_p1    │    155487 │    19 │    19 │     19 │ 19.38 MiB  │  93 │          50 │
138. │ post_day_A_5_c_p2    │    155487 │    19 │    19 │     19 │ 19.38 MiB  │  20 │          50 │
139. │ post_month_A_5_c_p1  │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
140. │ post_month_A_5_c_p2  │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
141. │ post_day_B_6_c_p1    │    155648 │    19 │    19 │     19 │ 9.69 MiB   │  18 │          50 │
142. │ post_day_B_6_c_p2    │    155648 │    19 │    19 │     19 │ 9.69 MiB   │  10 │          50 │
143. │ post_month_B_6_c_p1  │      8187 │     1 │     1 │      1 │ 632.72 KiB │   3 │          50 │
144. │ post_month_B_6_c_p2  │      8187 │     1 │     1 │      1 │ 632.72 KiB │   3 │          50 │
145. │ post_day_B_7_c_p1    │    155648 │    19 │    19 │     19 │ 10.59 MiB  │  27 │          50 │
146. │ post_day_B_7_c_p2    │    155648 │    19 │    19 │     19 │ 10.59 MiB  │  10 │          50 │
147. │ post_month_B_7_c_p1  │      8182 │     1 │     1 │      1 │ 1.23 MiB   │   4 │          50 │
148. │ post_month_B_7_c_p2  │      8182 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
149. │ post_day_B_8_c_p1    │    155648 │    19 │    19 │     19 │ 8.25 MiB   │  19 │          50 │
150. │ post_day_B_8_c_p2    │    155648 │    19 │    19 │     19 │ 8.25 MiB   │   9 │          50 │
151. │ post_month_B_8_c_p1  │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   8 │          50 │
152. │ post_month_B_8_c_p2  │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
153. │ post_day_B_9_c_p1    │    155648 │    19 │    20 │     19 │ 9.70 MiB   │  22 │          50 │
154. │ post_day_B_9_c_p2    │    155648 │    19 │    20 │     19 │ 9.70 MiB   │  12 │          50 │
155. │ post_month_B_9_c_p1  │      8192 │     1 │     1 │      1 │ 725.71 KiB │   7 │          50 │
156. │ post_month_B_9_c_p2  │      8192 │     1 │     1 │      1 │ 725.71 KiB │   3 │          50 │
157. │ post_day_B_10_c_p1   │    153261 │    19 │    19 │     19 │ 9.17 MiB   │  25 │          50 │
158. │ post_day_B_10_c_p2   │    153261 │    19 │    19 │     19 │ 9.17 MiB   │  10 │          50 │
159. │ post_month_B_10_c_p1 │      8191 │     1 │     1 │      1 │ 502.42 KiB │   3 │          50 │
160. │ post_month_B_10_c_p2 │      8191 │     1 │     1 │      1 │ 502.42 KiB │   3 │          50 │
161. │ post_day_C_11_c_p1   │    155648 │    19 │    20 │     19 │ 7.96 MiB   │  10 │          50 │
162. │ post_day_C_11_c_p2   │    155648 │    19 │    20 │     19 │ 7.96 MiB   │   8 │          50 │
163. │ post_month_C_11_c_p1 │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
164. │ post_month_C_11_c_p2 │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
165. │ post_day_C_12_c_p1   │    155647 │    19 │    19 │     19 │ 8.68 MiB   │  13 │          50 │
166. │ post_day_C_12_c_p2   │    155647 │    19 │    19 │     19 │ 8.68 MiB   │   9 │          50 │
167. │ post_month_C_12_c_p1 │      8192 │     1 │     1 │      1 │ 619.03 KiB │   3 │          50 │
168. │ post_month_C_12_c_p2 │      8192 │     1 │     1 │      1 │ 619.03 KiB │   2 │          50 │
169. │ post_day_C_13_c_p1   │    155648 │    19 │    20 │     19 │ 7.95 MiB   │  10 │          50 │
170. │ post_day_C_13_c_p2   │    155648 │    19 │    20 │     19 │ 7.95 MiB   │   8 │          50 │
171. │ post_month_C_13_c_p1 │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   8 │          50 │
172. │ post_month_C_13_c_p2 │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   4 │          50 │
173. │ post_day_C_14_c_p1   │    155648 │    19 │    19 │     19 │ 7.99 MiB   │  12 │          50 │
174. │ post_day_C_14_c_p2   │    155648 │    19 │    19 │     19 │ 7.99 MiB   │   8 │          50 │
175. │ post_month_C_14_c_p1 │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   6 │          50 │
176. │ post_month_C_14_c_p2 │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
177. │ post_day_C_15_c_p1   │    155648 │    19 │    19 │     19 │ 8.68 MiB   │  11 │          50 │
178. │ post_day_C_15_c_p2   │    155648 │    19 │    19 │     19 │ 8.68 MiB   │   8 │          50 │
179. │ post_month_C_15_c_p1 │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   5 │          50 │
180. │ post_month_C_15_c_p2 │      8192 │     1 │     1 │      1 │ 1.23 MiB   │   3 │          50 │
181. │ post_day_A_1_d_p1    │    489224 │     1 │    60 │     16 │ 3.73 MiB   │  27 │           1 │
182. │ post_day_A_1_d_p2    │    489224 │     1 │    60 │     16 │ 3.73 MiB   │  10 │           1 │
183. │ post_month_A_1_d_p1  │   4087644 │     1 │   500 │    422 │ 31.19 MiB  │ 111 │           1 │
184. │ post_month_A_1_d_p2  │   4087644 │     1 │   500 │    422 │ 31.19 MiB  │  36 │           1 │
185. │ post_day_A_2_d_p1    │    505608 │     1 │    62 │     15 │ 3.86 MiB   │  10 │           1 │
186. │ post_day_A_2_d_p2    │    505608 │     1 │    62 │     15 │ 3.86 MiB   │  10 │           1 │
187. │ post_month_A_2_d_p1  │   7039607 │     1 │   861 │    654 │ 53.71 MiB  │  90 │           1 │
188. │ post_month_A_2_d_p2  │   7039607 │     1 │   861 │    654 │ 53.71 MiB  │  45 │           1 │
189. │ post_day_A_3_d_p1    │    481032 │     1 │    59 │     17 │ 3.67 MiB   │  10 │           1 │
190. │ post_day_A_3_d_p2    │    481032 │     1 │    59 │     17 │ 3.67 MiB   │  10 │           1 │
191. │ post_month_A_3_d_p1  │   3391776 │     1 │   415 │    361 │ 25.88 MiB  │  28 │           1 │
192. │ post_month_A_3_d_p2  │   3391776 │     1 │   415 │    361 │ 25.88 MiB  │  28 │           1 │
193. │ post_day_A_4_d_p1    │    546568 │     1 │    67 │     16 │ 4.17 MiB   │  10 │           1 │
194. │ post_day_A_4_d_p2    │    546568 │     1 │    67 │     16 │ 4.17 MiB   │  10 │           1 │
195. │ post_month_A_4_d_p1  │  14310231 │     1 │  1751 │    913 │ 109.18 MiB │ 138 │           1 │
196. │ post_month_A_4_d_p2  │  14310231 │     1 │  1751 │    913 │ 109.18 MiB │  76 │           1 │
197. │ post_day_A_5_d_p1    │    489224 │     1 │    60 │     16 │ 3.73 MiB   │  10 │           1 │
198. │ post_day_A_5_d_p2    │    489224 │     1 │    60 │     16 │ 3.73 MiB   │  10 │           1 │
199. │ post_month_A_5_d_p1  │   3891250 │     1 │   476 │    407 │ 29.69 MiB  │  31 │           1 │
200. │ post_month_A_5_d_p2  │   3891250 │     1 │   476 │    407 │ 29.69 MiB  │  32 │           1 │
201. │ post_day_B_6_d_p1    │   2046980 │     1 │   251 │     52 │ 15.62 MiB  │  43 │           1 │
202. │ post_day_B_6_d_p2    │   2046980 │     1 │   251 │     52 │ 15.62 MiB  │  16 │           1 │
203. │ post_month_B_6_d_p1  │  26139719 │     1 │  3201 │    574 │ 199.43 MiB │ 149 │           1 │
204. │ post_month_B_6_d_p2  │  26139719 │     1 │  3201 │    574 │ 199.43 MiB │ 105 │           1 │
205. │ post_day_B_7_d_p1    │   1584276 │     1 │   196 │     29 │ 12.09 MiB  │  41 │           1 │
206. │ post_day_B_7_d_p2    │   1584276 │     1 │   196 │     29 │ 12.09 MiB  │  14 │           1 │
207. │ post_month_B_7_d_p1  │  26182857 │     1 │  3206 │    573 │ 199.76 MiB │ 109 │           1 │
208. │ post_month_B_7_d_p2  │  26182857 │     1 │  3206 │    573 │ 199.76 MiB │ 108 │           1 │
209. │ post_day_B_8_d_p1    │   1625053 │     1 │   201 │     39 │ 12.40 MiB  │  36 │           1 │
210. │ post_day_B_8_d_p2    │   1625053 │     1 │   201 │     39 │ 12.40 MiB  │  15 │           1 │
211. │ post_month_B_8_d_p1  │  25952364 │     1 │  3178 │    589 │ 198.00 MiB │ 115 │           1 │
212. │ post_month_B_8_d_p2  │  25952364 │     1 │  3178 │    589 │ 198.00 MiB │ 110 │           1 │
213. │ post_day_B_9_d_p1    │   1514850 │     1 │   186 │     35 │ 11.56 MiB  │  37 │           1 │
214. │ post_day_B_9_d_p2    │   1514850 │     1 │   186 │     35 │ 11.56 MiB  │  17 │           1 │
215. │ post_month_B_9_d_p1  │  25087086 │     1 │  3072 │    626 │ 191.40 MiB │ 111 │           1 │
216. │ post_month_B_9_d_p2  │  25087086 │     1 │  3072 │    626 │ 191.40 MiB │ 107 │           1 │
217. │ post_day_B_10_d_p1   │   1389453 │     1 │   172 │     52 │ 10.60 MiB  │  34 │           1 │
218. │ post_day_B_10_d_p2   │   1389453 │     1 │   172 │     52 │ 10.60 MiB  │  14 │           1 │
219. │ post_month_B_10_d_p1 │  25479295 │     1 │  3120 │    613 │ 194.39 MiB │ 107 │           1 │
220. │ post_month_B_10_d_p2 │  25479295 │     1 │  3120 │    613 │ 194.39 MiB │ 106 │           1 │
221. │ post_day_C_11_d_p1   │   2102656 │     1 │   258 │     53 │ 16.04 MiB  │  46 │           1 │
222. │ post_day_C_11_d_p2   │   2102656 │     1 │   258 │     53 │ 16.04 MiB  │  17 │           1 │
223. │ post_month_C_11_d_p1 │  26123309 │     1 │  3199 │    573 │ 199.31 MiB │ 105 │           1 │
224. │ post_month_C_11_d_p2 │  26123309 │     1 │  3199 │    573 │ 199.31 MiB │ 104 │           1 │
225. │ post_day_C_12_d_p1   │   1625054 │     1 │   201 │     38 │ 12.40 MiB  │  15 │           1 │
226. │ post_day_C_12_d_p2   │   1625054 │     1 │   201 │     38 │ 12.40 MiB  │  14 │           1 │
227. │ post_month_C_12_d_p1 │  26042475 │     1 │  3189 │    581 │ 198.69 MiB │ 108 │           1 │
228. │ post_month_C_12_d_p2 │  26042475 │     1 │  3189 │    581 │ 198.69 MiB │ 107 │           1 │
229. │ post_day_C_13_d_p1   │   2875928 │     2 │   353 │    106 │ 21.94 MiB  │  48 │           1 │
230. │ post_day_C_13_d_p2   │   2875928 │     2 │   353 │    106 │ 21.94 MiB  │  20 │           1 │
231. │ post_month_C_13_d_p1 │  25933480 │     1 │  3176 │    585 │ 197.86 MiB │ 105 │           1 │
232. │ post_month_C_13_d_p2 │  25933480 │     1 │  3176 │    585 │ 197.86 MiB │ 103 │           1 │
233. │ post_day_C_14_d_p1   │   1573956 │     1 │   194 │     27 │ 12.01 MiB  │  16 │           1 │
234. │ post_day_C_14_d_p2   │   1573956 │     1 │   194 │     27 │ 12.01 MiB  │  14 │           1 │
235. │ post_month_C_14_d_p1 │  26157252 │     1 │  3203 │    575 │ 199.56 MiB │ 105 │           1 │
236. │ post_month_C_14_d_p2 │  26157252 │     1 │  3203 │    575 │ 199.56 MiB │ 104 │           1 │
237. │ post_day_C_15_d_p1   │   1542836 │     1 │   191 │     41 │ 11.77 MiB  │  14 │           1 │
238. │ post_day_C_15_d_p2   │   1542836 │     1 │   191 │     41 │ 11.77 MiB  │  14 │           1 │
239. │ post_month_C_15_d_p1 │  25764679 │     1 │  3155 │    598 │ 196.57 MiB │ 107 │           1 │
240. │ post_month_C_15_d_p2 │  25764679 │     1 │  3155 │    598 │ 196.57 MiB │ 108 │           1 │
241. │ post_day_A_1_e_p1    │     16384 │     2 │     2 │      2 │ 976.00 KiB │   6 │           1 │
242. │ post_day_A_1_e_p2    │     16384 │     2 │     2 │      2 │ 976.00 KiB │   3 │           1 │
243. │ post_month_A_1_e_p1  │     16384 │     1 │     2 │      1 │ 975.65 KiB │   4 │           1 │
244. │ post_month_A_1_e_p2  │     16384 │     1 │     2 │      1 │ 975.65 KiB │   3 │           1 │
245. │ post_day_A_2_e_p1    │     16384 │     2 │     2 │      2 │ 975.99 KiB │   4 │           1 │
246. │ post_day_A_2_e_p2    │     16384 │     2 │     2 │      2 │ 975.99 KiB │   3 │           1 │
247. │ post_month_A_2_e_p1  │      8192 │     1 │     1 │      1 │ 228.33 KiB │   3 │           1 │
248. │ post_month_A_2_e_p2  │      8192 │     1 │     1 │      1 │ 228.33 KiB │   3 │           1 │
249. │ post_day_A_3_e_p1    │     16384 │     2 │     2 │      2 │ 975.69 KiB │   4 │           1 │
250. │ post_day_A_3_e_p2    │     16384 │     2 │     2 │      2 │ 975.69 KiB │   3 │           1 │
251. │ post_month_A_3_e_p1  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   4 │           1 │
252. │ post_month_A_3_e_p2  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
253. │ post_day_A_4_e_p1    │     16384 │     2 │     2 │      2 │ 975.99 KiB │   4 │           1 │
254. │ post_day_A_4_e_p2    │     16384 │     2 │     2 │      2 │ 975.99 KiB │   3 │           1 │
255. │ post_month_A_4_e_p1  │      8192 │     1 │     1 │      1 │ 487.76 KiB │   4 │           1 │
256. │ post_month_A_4_e_p2  │      8192 │     1 │     1 │      1 │ 487.76 KiB │   3 │           1 │
257. │ post_day_A_5_e_p1    │     16384 │     2 │     2 │      2 │ 975.05 KiB │   4 │           1 │
258. │ post_day_A_5_e_p2    │     16384 │     2 │     2 │      2 │ 975.05 KiB │   3 │           1 │
259. │ post_month_A_5_e_p1  │      8192 │     1 │     1 │      1 │ 487.14 KiB │   3 │           1 │
260. │ post_month_A_5_e_p2  │      8192 │     1 │     1 │      1 │ 487.14 KiB │   3 │           1 │
261. │ post_day_B_6_e_p1    │     16384 │     2 │     2 │      2 │ 975.99 KiB │   4 │           1 │
262. │ post_day_B_6_e_p2    │     16384 │     2 │     2 │      2 │ 975.99 KiB │   4 │           1 │
263. │ post_month_B_6_e_p1  │      8187 │     1 │     1 │      1 │ 487.69 KiB │   3 │           1 │
264. │ post_month_B_6_e_p2  │      8187 │     1 │     1 │      1 │ 487.69 KiB │   3 │           1 │
265. │ post_day_B_7_e_p1    │     16384 │     2 │     2 │      2 │ 975.88 KiB │   4 │           1 │
266. │ post_day_B_7_e_p2    │     16384 │     2 │     2 │      2 │ 975.88 KiB │   6 │           1 │
267. │ post_month_B_7_e_p1  │      8182 │     1 │     1 │      1 │ 487.40 KiB │   3 │           1 │
268. │ post_month_B_7_e_p2  │      8182 │     1 │     1 │      1 │ 487.40 KiB │   3 │           1 │
269. │ post_day_B_8_e_p1    │     16384 │     2 │     2 │      2 │ 975.99 KiB │   4 │           1 │
270. │ post_day_B_8_e_p2    │     16384 │     2 │     2 │      2 │ 975.99 KiB │   3 │           1 │
271. │ post_month_B_8_e_p1  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   4 │           1 │
272. │ post_month_B_8_e_p2  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
273. │ post_day_B_9_e_p1    │     16384 │     2 │     2 │      2 │ 976.00 KiB │   4 │           1 │
274. │ post_day_B_9_e_p2    │     16384 │     2 │     2 │      2 │ 976.00 KiB │   7 │           1 │
275. │ post_month_B_9_e_p1  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   4 │           1 │
276. │ post_month_B_9_e_p2  │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
277. │ post_day_B_10_e_p1   │     16384 │     2 │     2 │      2 │ 960.00 KiB │   7 │           1 │
278. │ post_day_B_10_e_p2   │     16384 │     2 │     2 │      2 │ 960.00 KiB │   3 │           1 │
279. │ post_month_B_10_e_p1 │      8191 │     1 │     1 │      1 │ 63.99 KiB  │   3 │           1 │
280. │ post_month_B_10_e_p2 │      8191 │     1 │     1 │      1 │ 63.99 KiB  │   3 │           1 │
281. │ post_day_C_11_e_p1   │     16384 │     2 │     2 │      2 │ 973.90 KiB │   4 │           1 │
282. │ post_day_C_11_e_p2   │     16384 │     2 │     2 │      2 │ 973.90 KiB │   3 │           1 │
283. │ post_month_C_11_e_p1 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
284. │ post_month_C_11_e_p2 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
285. │ post_day_C_12_e_p1   │     16384 │     2 │     2 │      2 │ 973.26 KiB │   4 │           1 │
286. │ post_day_C_12_e_p2   │     16384 │     2 │     2 │      2 │ 973.26 KiB │   3 │           1 │
287. │ post_month_C_12_e_p1 │      8192 │     1 │     1 │      1 │ 487.99 KiB │   3 │           1 │
288. │ post_month_C_12_e_p2 │      8192 │     1 │     1 │      1 │ 487.99 KiB │   3 │           1 │
289. │ post_day_C_13_e_p1   │     16384 │     2 │     2 │      2 │ 974.99 KiB │   4 │           1 │
290. │ post_day_C_13_e_p2   │     16384 │     2 │     2 │      2 │ 974.99 KiB │   3 │           1 │
291. │ post_month_C_13_e_p1 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   4 │           1 │
292. │ post_month_C_13_e_p2 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
293. │ post_day_C_14_e_p1   │     16384 │     2 │     2 │      2 │ 976.00 KiB │   4 │           1 │
294. │ post_day_C_14_e_p2   │     16384 │     2 │     2 │      2 │ 976.00 KiB │   3 │           1 │
295. │ post_month_C_14_e_p1 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   4 │           1 │
296. │ post_month_C_14_e_p2 │      8192 │     1 │     1 │      1 │ 488.00 KiB │   3 │           1 │
297. │ post_day_C_15_e_p1   │     16384 │     2 │     2 │      2 │ 974.48 KiB │   4 │           1 │
298. │ post_day_C_15_e_p2   │     16384 │     2 │     2 │      2 │ 974.48 KiB │   3 │           1 │
299. │ post_month_C_15_e_p1 │      8192 │     1 │     1 │      1 │ 487.79 KiB │   3 │           1 │
300. │ post_month_C_15_e_p2 │      8192 │     1 │     1 │      1 │ 487.79 KiB │   3 │           1 │
     └─log_comment──────────┴─read_rows─┴─parts─┴─marks─┴─ranges─┴─bytes──────┴──ms─┴─result_rows─┘
```

#### T1 sanity post: p1/p2 identical rows+marks?
```sql
WITH splitByChar('_', log_comment) AS p SELECT countIf(p[6]='p1') p1, countIf(p[6]='p2') p2, uniqExact(arrayStringConcat(arraySlice(p,1,5),'_')) combos, uniqExact((arrayStringConcat(arraySlice(p,1,5),'_'), read_rows, ProfileEvents['SelectedMarks'])) combos_x_metrics FROM system.query_log WHERE type='QueryFinish' AND log_comment LIKE 'post\_%' FORMAT PrettyCompactMonoBlock
```
```
   ┌──p1─┬──p2─┬─combos─┬─combos_x_metrics─┐
1. │ 150 │ 150 │    150 │              150 │
   └─────┴─────┴────────┴──────────────────┘
```

#### T1 result correctness: same answers on both tables? (shape a counts)
```sql
SELECT t.tier, t.mint, (SELECT count() FROM bench.trades_day WHERE mint=t.mint) d, (SELECT count() FROM bench.trades_month WHERE mint=t.mint) m FROM bench.mints t ORDER BY tier, mint FORMAT PrettyCompactMonoBlock
```
```
Received exception from server (version 25.3.8):
Code: 1. DB::Exception: Received from localhost:9000. DB::Exception: Resolved identifier 't.mint' in parent scope to expression 't.mint' with correlated column 'mint'. In scope (SELECT count() FROM bench.trades_day WHERE mint = t.mint) AS d. (UNSUPPORTED_METHOD)
(query: SELECT t.tier, t.mint, (SELECT count() FROM bench.trades_day WHERE mint=t.mint) d, (SELECT count() FROM bench.trades_month WHERE mint=t.mint) m FROM bench.mints t ORDER BY tier, mint FORMAT PrettyCompactMonoBlock)
command terminated with exit code 1
(rc=1)
```

#### T1 result correctness: same per-mint counts on both tables (JOIN form)
```sql
SELECT m.tier, m.mint, d.c AS day_count, mo.c AS month_count, d.c = mo.c AS same FROM bench.mints m LEFT JOIN (SELECT mint, count() c FROM bench.trades_day WHERE mint IN (SELECT mint FROM bench.mints) GROUP BY mint) d USING (mint) LEFT JOIN (SELECT mint, count() c FROM bench.trades_month WHERE mint IN (SELECT mint FROM bench.mints) GROUP BY mint) mo USING (mint) ORDER BY tier, mint FORMAT PrettyCompactMonoBlock SETTINGS max_threads=2
```
```
    ┌─tier─┬─m.mint───────────────────────────────────────┬─day_count─┬─month_count─┬─same─┐
 1. │ A    │ 6mYcNBqiior9gYj4S4x2jDnd3JjggmGvax4wYhUphga  │       245 │         245 │    1 │
 2. │ A    │ 757jFkG6Y65ghwubn921XL4kQKXZ4vAgU1nhfTEKtMwo │       342 │         342 │    1 │
 3. │ A    │ Ckit5s1Cpc3RdMh1HrhfW2nAy4PnkkgjXgXMeykbpump │      2386 │        2386 │    1 │
 4. │ A    │ CudisfkgWvMKnZ3TWf6iCuHm8pN2ikXhDcWytwz6f6RN │       405 │         405 │    1 │
 5. │ A    │ FW9p66Bsgdp5fNYdfEuseNBin8Zw3Ziqm5R1jHmXpump │       871 │         871 │    1 │
 6. │ B    │ 2ACXK55aGTxDLbcujV3GW2EoFYDdLkBtqLd9KRFNpump │       739 │         739 │    1 │
 7. │ B    │ 4TBkz8gNxE4D3cLorHLQnh8G4F17LZa4Sdg999gJpump │       360 │         360 │    1 │
 8. │ B    │ DLjYLgKN8HTVMTGvV1L3v8BLTupeJBBq5dB5nZWgyeEu │      1796 │        1796 │    1 │
 9. │ B    │ EXPquAt51j4i3uD2fvfLSUCtoyZjB4zfmHq8ySgUpump │      1287 │        1287 │    1 │
10. │ B    │ oo9m2y2XzG1Az3B2BUtvjPqd4RJTmzsynV74fLqpump  │       689 │         689 │    1 │
11. │ C    │ 46psgT6rPDpWw4QsXTSWWmQLLJH7Nt9ywFsehP6opump │       672 │         672 │    1 │
12. │ C    │ 5q7C2R9Jok73JCyGg3BhGiC9ioyQrUgHbhFejjhQzzhe │      1827 │        1827 │    1 │
13. │ C    │ C2R18WC2nLwag9JdnyNs2eg7ZcWjUEnS7WpoirwYJQ1p │       665 │         665 │    1 │
14. │ C    │ GZU8jzQtMYdH8BaeLNVfyuacGNbLfTtHhr1L9knNpump │      1101 │        1101 │    1 │
15. │ C    │ Hn7fUYuKKqYTWS3sAL6wPLWcxmQvsmoPyi9mSpwzg1Lc │       614 │         614 │    1 │
    └──────┴──────────────────────────────────────────────┴───────────┴─────────────┴──────┘
```

### T1 conclusions (25.3 measured; prod is 24.8 — the MergeTree index/partition mechanics measured here are version-independent in design, but the numbers must be re-run on 24.8 before use)

Data: 40.07 M rows / 3.95 GiB per copy (1/8 of mints, all 19 data-bearing days). Compression is identical: day 3.95 GiB (ratio 3.02) vs month 3.95 GiB (ratio 3.05) — **month partitions give no compression benefit** (~1 %) on this schema.

**Read floor per single-mint query = (number of parts whose PK range covers the mint) x 1 granule (8192 rows)**, independent of how much data the mint actually has and independent of tier (A/B/C are indistinguishable):

| shape (median over 15 mints, max in brackets) | day, unmerged (86 parts) | day, OPTIMIZEd (19 parts) | month, unmerged (11 parts) | month, OPTIMIZEd (1 part) |
|---|---|---|---|---|
| (a) `count() WHERE mint=?` rows / marks / parts | 368,640 (393,216) / 45 (48) / 45 (48) | 155,648 (163,840) / 19 (20) / 19 | 49,152 (57,344) / 6 (7) / 6 | 8,192 (16,384) / 1 (2) / 1 |
| (b) `mint=? AND slot >= mid` | 221,184 (311,296) / 27 (38) / 27 (38) | 81,920 (114,688) / 10 (14) / 10 (14) | 49,152 (57,344) / 6 (7) / 6 | 8,192 (16,384) / 1 (2) / 1 |
| (c) tape `mint=? ORDER BY slot DESC LIMIT 50` | 368,640 (393,216) / 45 (48) / 45 (48) | 155,648 / 19 (20) / 19 | 49,152 / 6 (7) / 6 | 8,192 / 1 (2) / 1 |
| (d) slot window `slot BETWEEN s AND s+2000` (no mint) | 1,543,481 (2,418,653) / 191 (297) / 2 (8) | 1,542,836 (2,875,928) / 191 (353) / 1 (2) | 16,351,394 (26,081,528) / 2,003 (3,197) / 1 (5) | 25,764,679 (26,182,857) / 3,155 (3,206) / 1 |
| (e) "today" `mint=? AND block_time >= d1-1d` | 57,344 (73,728) / 7 (9) / 7 (9) | 16,384 / 2 / 2 | 32,768 (40,960) / 4 (5) / 4 | 8,192 (16,384) / 1 (2) / 1 |
| bytes read, shape (a) median | 18.6 MiB | 7.9 MiB | 2.5 MiB | 424 KiB |
| duration, shape (a) median (warm, max_threads=2) | 15 ms | 7 ms | 4 ms | 3 ms |
| duration, shape (c) median | 21 ms | 10 ms | 5 ms | 3 ms |
| duration, shape (d) median | 20 ms | 14 ms | 71 ms | 104 ms |

Readings:
- Day partitions cost single-mint reads **19x rows/marks/bytes** vs one month part when fully merged (155,648 vs 8,192 rows; 7.9 MiB vs 424 KiB) and ~8x while unmerged (45 vs 6 parts). The mint predicate cannot prune by partition, so every day-part in whose `(min mint, max mint)` range the mint falls is opened and contributes one granule; a mint that traded on 1 day still touches all 19 day-parts (tier C = tier A). This is the structural floor for mint-first tables partitioned by time; it scales with parts, not with data volume of the mint.
- The tape shape (c) is the same floor as (a): ORDER BY slot DESC LIMIT 50 still reads 1 granule from every covering part (19 on day) before merging; read-in-order does not remove the per-part cost.
- The slot-window shape (d) goes the other way: day partitions + the `idx_slot` minmax skip index confine it to 1-2 parts / ~190 marks (1.5 M rows), while the single month part reads 3,155 of 4,906 marks (25.8 M rows, 197 MiB, 104 ms) — a 17x penalty, because inside a mint-first part slots are scattered across nearly every granule so the minmax index cannot skip. Any reader that scans by slot range (backfill, gap check, "last N slots") needs a slot-ordered table or day partitions.
- The "today" shape (e) is 2 parts / 16,384 rows on day (partition pruning to 20260924+20260925) vs 1 part / 8,192 on month (minmax on block_time prunes granules inside the part): month still wins but only 2x.
- Wall-clock differences are small in absolute terms here (3-20 ms) because the whole sample (3.95 GiB) fits in page cache on this 16 GiB node; the rows/marks/bytes ratios are what transfer to prod where the working set (32+ GiB per copy, 49 TiB/day reads) does not fit in cache.

## Step 8 — cleanup

#### DROP DATABASE bench
```sql
DROP DATABASE bench SYNC
```
```

```

#### verify bench gone + pulse untouched + disk
```sql
SELECT name FROM system.databases ORDER BY name FORMAT TSV; SELECT name, total_rows FROM system.tables WHERE database='pulse' AND name='trades' FORMAT TSV; SELECT formatReadableSize(free_space) free FROM system.disks FORMAT TSV
```
```
INFORMATION_SCHEMA
default
information_schema
ops
pulse
system
wt
trades	316630020
27.32 GiB
```
statefulset.apps/clickhouse scaled

```
$ kubectl -n ft-1 scale sts/clickhouse --replicas=0   # 2026-09-30T15:14:56Z
NAME         READY   AGE
clickhouse   0/0     22d
No resources found in ft-1 namespace.
```

Session ended 2026-09-30T15:14:58Z. All bench objects dropped; `pulse.*` untouched; StatefulSet scaled back to 0 (node pool autoscaler will reclaim the node).
