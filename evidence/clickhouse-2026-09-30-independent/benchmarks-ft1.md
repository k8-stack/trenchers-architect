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
