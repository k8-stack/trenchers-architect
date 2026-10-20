# L6: ClickHouse latency, tail latency and contention for candle reads and writes

Lane L6 of the candle latency investigation. Read-only. Production ClickHouse `clickhouse-0` (24.8.14.39) via `chq.sh` (`--readonly 1`), system tables only. Raw queries and output: `L6-ch.txt` (same folder). Run 2026-10-20 around 08:00Z.

Days: 10-19 full day (00:00Z to 24:00Z). 10-20 from 00:00Z to about 07:58Z (28,713 s of metric_log). ClickHouse uptime 298,829 s, so no ClickHouse restart in the window (MEASURED).

Labels: MEASURED (system tables), CODE (`solana-terminal` at `97913ebbf`), INFERRED, ESTIMATE, UNKNOWN.

## 1. Headline

1. **Chart reads are fast in ClickHouse and their tail is CPU queueing, not work.** S2 p50 14 ms, p99 97 ms. S1 p50 19 ms, p99 86 ms. From p50 to p99 the user CPU per query barely moves (10 to 14-17 ms), parts stay at 3-7, but OS CPU wait grows 20-60x (1.6 to 102 ms for S2, 5.7 to 109 ms for S1). MEASURED.
2. **The box has 4 vCPUs in total.** `CGroupMaxCPU` = 4 and the host shows exactly CPU0-CPU3. ClickHouse is about 93 % of the host CPU (1.14 of 1.22 cores on 10-19). Runnable threads p99 17, load1 p99 9-11, max 22.5. MEASURED.
3. **Chart tails line up with chart bursts, not with the ATH lanes.** In seconds that hold a chart read of 150 ms or more, chart reads run at 67 a second (vs 12), 108 queries a second (vs 35), and about 10 queries are running (vs 2.4). Background CPU is lower in those seconds (274 vs 452 ms/s), because the ATH lanes are preempted. Per-minute correlation of chart p99 with ATH concurrency is -0.01; with merges 0.08. MEASURED.
4. **Isolation already exists inside one user.** Chart reads carry `priority=1, max_threads=4`. ATH and other background reads carry `priority=10, max_threads=1`. Preemption is active: `QueryPreempted` > 0 in 4,915 seconds on 10-19, up to 22 queries paused at once. CODE + MEASURED. All lanes still share one user (`trenchers`), one `default` profile and one 56-query cap.
5. **The two code 202 hits since 10-17 were chart bursts.** 10-19 19:30:59Z: about 78 `chart_1m`, 37 `chart_1s` and 27 `chart_trades_exist` in flight, 0 ATH. 10-20 06:16:19Z: 47 `search_mint_in` and 34 `chart_1s`. MEASURED (1 s overlap count).
6. **Cold reads cost 2-3x.** A mint read again after more than 10 min idle: S2 p50 40 / p99 234 ms vs 14 / 92 ms warm. The cause is OS page-cache misses (716 KB vs 5 KB per query), not the mark cache (miss rate 0.3-0.9 %, cache 0.6 of 2 GiB, never full). The page cache (about 23 GB) is churned by about 3.3 TB/day of physical reads from `ath_seed` raw-trade reads, `cohort_backfill` and `counters_rebuild`. MEASURED.
7. **Inserts are not slowed by ATH reads, but are by CPU.** `pulse.trades` insert p50 582 ms, p99 960 ms (10-19). Insert mean is 571 ms in minutes under 1 core and 810 ms in minutes at 2+ cores; correlation with insert CPU wait 0.91, with ATH concurrency 0.13. MV push is about 300 ms of the p50; `candles_q_1s_mv` alone is 136 ms. MEASURED.

## 2. Per-shape latency (query_duration_ms, QueryFinish only)

10-19 full day. 10-20 to about 08:00Z in brackets. MEASURED.

| hash | shape / path | calls | p50 | p90 | p95 | p99 | p99.9 | max |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 12749628551328552072 | S2 SOL `candles_1s` | 141,850 (17,771) | 14 (17) | 44 (64) | 58 (82) | 97 (131) | 171 (222) | 503 (370) |
| 1257712733717235287 | S1 USD `candles_usd_1s` | 77,296 (6,163) | 19 (22) | 45 (43) | 56 (52) | 86 (92) | 156 (177) | 498 (356) |
| 1125226038451476187 | SOL `candles_1m` 1m-30m | 9,433 (2,558) | 22 (32) | 83 (107) | 125 (145) | 284 (268) | 564 (353) | 985 |
| 4314881246932619730 | SOL `candles_1m` 1H, 32-day window | 3,912 (420) | 65 (66) | 153 (146) | 235 (280) | 463 (567) | 929 (805) | 1,192 |
| 14198015302267284060 | USD `candles_usd_1m` 1H from 10-06 floor | 3,836 (406) | 35 (39) | 88 (92) | 123 (156) | 234 (225) | 409 (560) | 908 |
| 16839213028177619289 | USD `candles_usd_1m` 1m-15m | 3,059 (687) | 28 (25) | 113 (115) | 165 (165) | 382 (281) | 556 (637) | 647 |
| 1952806147928659920 | SOL `candles_1m` variant, runs at priority 10, max_threads 1 | 573 (577) | 90 (126) | 233 (454) | 447 (574) | 873 (816) | 1,449 | 1,449 |
| 16047191825165107093 | SOL `candles_1s` variant, priority 10, max_threads 1 | 573 (577) | 59 (60) | 137 (184) | 225 (231) | 437 (330) | 813 | 813 |
| 13633684539976725562 | DQ ATH lane (contrast) | 1,367 (448) | 2,431 | 3,449 | 3,884 | 4,699 | 4,987 | 4,998 |
| 9948451215691862526 | ATH clean-peak batch (contrast) | 7,889 (2,973) | 473 | 890 | 1,108 | 1,893 | 7,205 | 9,718 |

The ClickHouse numbers fit E2's client side: `mv_1s` read p50 18 ms vs ClickHouse 14-19 ms; `mv_1m` p99 441 ms vs ClickHouse 234-463 ms. So ClickHouse time is most of the MV read, and HTTP plus decode adds a few ms at p50. INFERRED (different windows).

## 3. What makes the p99 slow (10-19, average per bucket)

Buckets are by the hash's own quantiles. CPU wait, user time and disk-read time are summed over the query's threads, so they can exceed wall time. OSIOWait is 0 everywhere (not collected). Uncompressed cache hits are 0 everywhere (`use_uncompressed_cache` is off; the 8 GiB cache is unused, `UncompressedCacheBytes` = 0). Network send events are 0 (HTTP interface). MEASURED.

| hash | bucket | n | wall ms | user CPU ms | CPU wait ms | disk read ms | parts | rows read | mark misses | OS read KB |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| S2 ...072 | <= p50 | 73,043 | 11 | 10.1 | 1.6 | 0.2 | 2.4 | 9.9 K | 0.06 | 0.3 |
| S2 | p90-p99 | 12,768 | 60 | 11.7 | 48.8 | 0.9 | 3.5 | 13.5 K | 0.07 | 50 |
| S2 | >= p99 | 1,442 | 129 | 13.5 | 102 | 16.9 | 4.1 | 17.5 K | 0.19 | 302 |
| S1 ...287 | <= p50 | 39,043 | 12 | 9.9 | 5.7 | 0.5 | 4.7 | 21.7 K | 0.10 | 6 |
| S1 | p90-p99 | 7,041 | 57 | 15.3 | 57.3 | 2.7 | 6.2 | 31.7 K | 0.09 | 83 |
| S1 | >= p99 | 803 | 113 | 17.4 | 109 | 27.1 | 6.9 | 37.3 K | 0.24 | 509 |
| 1m-30m ...187 | <= p50 | 4,770 | 14 | 11.5 | 4.0 | 0.4 | 4 | 27 K | 0.11 | 30 |
| 1m-30m | >= p99 | 95 | 454 | 102 | 650 | 360 | 68.5 | 479 K | 18.9 | 15,227 |
| SOL 1H ...730 | <= p50 | 2,008 | 52 | 70.9 | 28.7 | 3.9 | 136 | 976 K | 0.37 | 86 |
| SOL 1H | p90-p99 | 357 | 242 | 164 | 366 | 112 | 141 | 1.02 M | 2.8 | 12,786 |
| SOL 1H | >= p99 | 40 | 652 | 329 | 1,092 | 822 | 139 | 1.04 M | 129 | 54,491 |
| USD 1H ...060 | <= p50 | 1,936 | 26 | 31.5 | 20.1 | 4.6 | 58.7 | 371 K | 0.6 | 314 |
| USD 1H | >= p99 | 39 | 319 | 79.6 | 451 | 381 | 62.5 | 399 K | 3.1 | 10,481 |
| USD 1m-15m ...289 | <= p50 | 1,539 | 14 | 11.5 | 8.8 | 1.3 | 8.1 | 40 K | 0.47 | 101 |
| USD 1m-15m | >= p99 | 31 | 450 | 57 | 462 | 814 | 30 | 181 K | 8.8 | 11,447 |

Full ProfileEvents diff for S1 (fast <= 19 ms vs slow >= 86 ms), MEASURED: `OSCPUWaitMicroseconds` 5.7 to 109 ms, `ThreadPoolReaderPageCacheMissElapsedMicroseconds` 1.8 to 85 ms (in 225 of 803 slow queries), `SynchronousReadWaitMicroseconds` 0.5 to 36 ms, `WaitMarksLoadMicroseconds` 0.07 to 3.0 ms, `PartsLockWaitMicroseconds` 0.2 to 4.0 ms, `ContextLockWaitMicroseconds` 0.07 to 6.6 ms (12 queries). No `ReadBackoff`. No ConcurrencyControl events exist on this version (UNKNOWN whether the soft thread limit ever delays a query).

Reading the table:
- **1s reads (S1, S2):** the tail is CPU wait first, page-cache misses second. Work (parts, rows, user CPU) is almost flat. MEASURED.
- **1m short windows (1m-30m, USD 1m-15m):** the tail is a different, wider window: 4 to 68 parts and 27 K to 479 K rows. Then CPU wait and disk reads on top. MEASURED.
- **1H reads:** always touch 136-141 parts (SOL) or 59-63 (USD), even at p50. p50 already costs 71 ms of CPU. The tail adds CPU wait (1.1 s summed) and disk reads (0.8 s summed, 54 MB from disk, 129 mark misses): old daily partitions that fell out of the page cache. MEASURED.
- Read amplification (rows read / rows returned, 10-19): S2 531x, S1 100x, SOL 1H 24,939x, USD 1H 16,480x, 1m-30m 945x. Results are small: 2.7-21 KB average, p99 125 KB. MEASURED.

Example of one tail moment (10-19 13:34:49-13:35:21Z), MEASURED: an `INSERT INTO pulse.trades_marks SELECT ... FROM pulse.trades` with no lane and no priority (`max_threads=4`, 32.3 s, 4.7 GiB read, 47 s user CPU, 13 s page-cache-miss time) ran while S2 reads waited about 400 ms each on mark loading (`WaitMarksLoad` 392-410 ms) and other reads waited 0.3-1.3 s on page-cache misses. That minute has the worst S p99 of 10-19 (401 ms).

## 4. Contention

### 4.1 Box and load (MEASURED)

| | 10-19 | 10-20 to 08:00Z |
|---|---:|---:|
| CPUs (cgroup and host) | 4 | 4 |
| Host CPU, cores avg | 1.22 | 1.32 |
| Host user CPU p99 / max, cores | 2.77 / 3.67 | 2.89 / 3.64 |
| ClickHouse CPU, cores avg (metric_log) | 1.14 | about 1.1 |
| ClickHouse CPU wait, cores avg | 0.38 | 0.2-0.7 by hour |
| Runnable threads avg / p99 | 3.1 / 17 | 3.0 / 18 |
| load1 avg / p99 | 2.28 / 9.0 | 2.86 / 10.9 |
| Running queries avg / p99 / max | 1.25 / 9 / 50 | 1.44 / 10 / 33 |
| Merges and mutations running, avg / max | 0.15 / 14 | 0.19 / 12 |
| Seconds with a preempted query | 4,915 (max 22 at once) | 2,104 (max 26) |
| Pod memory used / limit | 25.7 / 25.8 GB (page cache included) | |
| OS page cache | about 23 GB | |

Average CPU is low. The tails come from sub-second bursts: about 10 queries x up to 4 threads on 4 cores. In slow seconds ClickHouse used only 2.3 cores (by finish-second attribution) yet logged 8.3 core-seconds of CPU wait per second. INFERRED: queueing at sub-second scale (and possibly CFS quota throttling) that per-second averages hide.

### 4.2 Seconds with a slow chart read vs other seconds (10-19, MEASURED)

| | seconds | queries / s | S1+S2 reads / s | chart reads / s | distinct S mints / s | query busy ms / s | interactive CPU ms / s | background CPU ms / s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| has an S read >= 150 ms | 97 | 108 | 50 | 68 | 35 | 7,256 | 1,346 | 274 |
| other seconds with S reads | 21,581 | 35 | 10 | 12 | 8 | 1,635 | 345 | 452 |

The same split by finish second, from metric_log: running queries 2.4 (fast) / 5.4 (60-150 ms) / 10.0 (>= 150 ms); CPU wait 1.1 / 3.5 / 8.3 cores; merges 0.25 / 0.35 / 0.37. MEASURED.

Per-minute correlation of S p99 (578 minutes with >= 20 S reads, 10-19): ATH concurrency -0.01, ATH CPU -0.10, inserts 0.14, merges 0.08, ClickHouse CPU 0.15, own call rate 0.14, running queries 0.18, CPU wait 0.23. All weak. Minute averages hide the second-level bursts. MEASURED.

### 4.3 Worst moments with timestamps (MEASURED)

| when (Z) | what | chart effect |
|---|---|---|
| 10-19 13:34:49-13:35:21 | `trades_marks` INSERT SELECT, no lane, 32 s, 4.7 GiB | worst S p99 of the day: 401 ms; mark-load waits about 400 ms |
| 10-19 19:05-19:45 | chart surge: up to 18,625 chart reads per 5 min, 306 mints, one indexer client, no restart. Seconds of 150-186 chart reads for 60-100 mints (19:15:59, 19:16:11, 19:18:13...) | chart p99 95 to 166 ms; code 202 at 19:30:59 (2 `chart_1s`, 1 `chart_trades_exist`, 1 `chart_from_trades`) |
| 10-19 19:30:59 | 35 mints x (SOL 1m + USD 1m) issued within 0.6 s, plus 107 S2 reads for 47 mints | 202 cap hit. INFERRED: a multi-mint page or prefetch |
| 10-20 06:07-06:09 | indexer restart (writer 10.224.0.100 to 10.224.0.108 at 06:07): S reads 2,152-2,162 per min (normal about 250), `chart_1m` 797-845 per min | S p50 15 to 39-47 ms, S p99 52-77 to 101-180 ms, `chart_1m` p99 805 / 510 ms, CPU wait 9.06 cores in 06:07 |
| 10-20 06:16:19 | 47 `search_mint_in` + 34 `chart_1s` in flight | code 202 (1 `chart_1s`, 1 `chart_from_trades`) |
| lightweight-delete batches (10-19 05:19-09:41, 10-20 05:21-07:55) | 200-1,331 MutatePart per minute on candle tables | chart p99 in those minutes 9-172 ms (one 637), mark misses up to 7 per query (avg 0.5). Small effect |

### 4.4 Where the CPU goes (10-19, query CPU seconds, MEASURED)

`trades_insert` 16,835 (MV push included). `ath_seed` 10,886. `ath_candle_floor` 8,078. `cohort_backfill` 5,758. `cohort_birth` 3,277. `token_card_lookup` 3,036. `chart_1s` 2,843. `terminal_holder_flows` 2,739 (priority 1, no max_threads). `counters_reconcile` 2,059. `chart_1m` 859.

CPU wait vs CPU by lane: `chart_1s` waited 3,205 s for 2,843 s of CPU and `chart_1m` 1,150 s for 859 s (ratio above 1). Background lanes with `max_threads=1` wait 0.05-0.3 s per CPU second (`ath_candle_floor` 503 / 8,078). MEASURED. INFERRED: 4-thread interactive reads fan out more threads than the 4 cores can run at once in a burst, and pay for it in wait.

Merges are cheap: all candle-table merges total about 1,000 s/day (about 0.012 cores). MEASURED.

## 5. Settings and isolation (MEASURED unless marked)

Server (`system.server_settings`, changed): `max_concurrent_queries` 1000, `concurrent_threads_soft_limit_ratio_to_cores` 2 (8 query threads on 4 cores), `background_pool_size` 16, `mark_cache_size` 2 GiB (used 0.42 to 0.60 GB, 0.86 M to 1.34 M files, growing, no eviction), `uncompressed_cache_size` 8 GiB (unused), `index_mark_cache_size` 5 GiB, `max_server_memory_usage` 20 GB, `page_cache_size` 0, `keep_alive_timeout` 10, `max_connections` 4096. No workload scheduling: `system.workloads` does not exist on 24.8 (SQL workloads came later).

Users and profiles:
- All app lanes run as one user, `trenchers`, which inherits only the `default` profile: `max_concurrent_queries_for_user` 56, `max_memory_usage` 4 GB, `max_memory_usage_for_user` 12 GB, `max_execution_time` 600.
- Profiles `st_interactive` (priority 1, 24 concurrent, 30 s, 40 M rows) and `st_background` (priority 10, `max_threads` 1, 4 concurrent, 400 MB) exist in `users.xml` but apply to no user (`apply_to_list` empty) and no query sets `profile`. MEASURED.
- The lane is set per query instead (CODE: `trade_backfill.rs:1706` `guard_settings_lane`, `lane_setting_pairs_for`): interactive = `priority 1`, `max_threads 4`; background = `priority 10`, `max_threads 1`, filesystem-cache bypass. Seen on the queries: chart reads `max_threads 4, priority 1, max_execution_time 5, max_result_rows 2000`; ATH `max_threads 1, priority 10, max_execution_time 5 or 10`. MEASURED.
- Shapes without any lane: `trades_insert` (no priority), the `trades_marks` INSERT SELECT (`max_threads 4`, no priority), 254 `chart_1m` probes on 10-20 (hash 1023842104569130757, 1 row, no settings), `terminal_holder_flows` and `trader_funders` (priority 1, default threads). MEASURED.
- Interface: every candle query uses HTTP (`interface` 2), `clickhouse-rs/0.13.3`, `FORMAT RowBinary`. Compression is a URL option and is not visible in `query_log` (UNKNOWN).

## 6. Insert path (MEASURED)

`pulse.trades` inserts (query_id `st-indexer:trades:%`):

| day | inserts | p50 | p90 | p99 | p99.9 | max | rows written per insert (all targets) | parts per insert | CPU ms | CPU wait ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10-19 | 19,305 | 582 | 660 | 960 | 2,019 | 4,654 | 4,435 | 11.7 | 872 | 28 |
| 10-20 | 6,179 | 608 | 709 | 1,137 | 2,959 | 6,419 | 4,821 | 14 | 934 | 40 |

No delayed inserts, no deduplicated blocks, no async inserts. Settings: `max_insert_threads 1`, `max_insert_block_size 100000`, `deduplicate_blocks_in_dependent_materialized_views 1`, a dedup token per insert. `parallel_view_processing` is not set, so views run one after another (INFERRED from default).

MV push per view (`system.query_views_log`, 10-19, ms):

| view | p50 | p90 | p99 | max | rows written | total s/day |
|---|---:|---:|---:|---:|---:|---:|
| `candles_q_1s_mv` | 136 | 154 | 234 | 1,142 | 56 | 2,742 |
| `candles_usd_1s_mv` | 58 | 66 | 111 | 694 | 380 | 1,183 |
| `candles_1s_mv` | 54 | 61 | 101 | 487 | 380 | 1,091 |
| `pool_candles_1s_mv` | 30 | 34 | 64 | 382 | 0 | 349 |
| `mint_daily_mv` | 5 | 6 | 16 | 128 | 188 | 103 |
| `trader_pnl_daily_mv` | 3 | 5 | 17 | 435 | 862 | 80 |
| `candles_1m_mv` (cascade from 1s) | 3 | 5 | 17 | 499 | 189 | 74 |
| `candles_q_1m_mv` | 3 | 4 | 17 | 114 | 34 | 73 |
| `candles_usd_1m_mv` | 2 | 3 | 14 | 398 | 189 | 51 |
| others (gfee, trades_marks, price_summary, pool 1m) | 0-4 | | | | | 56 |

Sum of view p50s is about 300 ms of the 582 ms insert p50. `candles_q_1s_mv` costs 2.5x the SOL view while writing 7x fewer rows. Its cause is UNKNOWN (settling read: its `create_table_query`). 10-20 has the same profile.

Do inserts slow down under reads? Per minute on 10-19 (1,440 minutes): correlation of insert mean with ATH concurrency 0.13, with interactive concurrency 0.56, with background concurrency 0.49, with ClickHouse CPU 0.53, with insert CPU wait 0.91. Insert mean 571 ms under 1 core, 611 ms at 1-2 cores, 810 ms at 2+ cores (36 minutes). MEASURED. So inserts slow with total CPU, and ATH lanes are a small part of that.

Part creation: one new part per target per insert (about 19.6 K NewPart per candle table per day, 1-5 ms each). Merges keep up. MEASURED.

## 7. Cold vs warm (MEASURED)

First read of a mint in the day, read after more than 10 min idle, and repeat within 10 min (10-19):

| hash | kind | n | p50 | p99 | page-cache miss KB | mark misses | CPU wait ms |
|---|---|---:|---:|---:|---:|---:|---:|
| S2 | first of day | 3,800 | 28 | 162 | 83 | 0.27 | 28 |
| S2 | after > 10 min idle | 937 | 40 | 234 | 716 | 0.78 | 45 |
| S2 | repeat < 10 min | 137,113 | 14 | 92 | 5 | 0.05 | 12 |
| S1 | first of day | 3,500 | 21 | 103 | 86 | 0.20 | 22 |
| S1 | after > 10 min idle | 877 | 33 | 185 | 765 | 0.75 | 40 |
| S1 | repeat < 10 min | 72,919 | 19 | 83 | 13 | 0.07 | 19 |
| SOL 1H | first of day | 1,140 | 63 | 474 | 1,959 | 2.0 | 99 |
| SOL 1H | after > 10 min idle | 385 | 84 | 760 | 7,856 | 12.6 | 162 |
| SOL 1H | repeat < 10 min | 2,387 | 63 | 370 | 603 | 0.31 | 93 |

- Mark cache is not the cold factor: hourly miss rate 0.26-0.91 %, cache 0.42-0.60 GB of 2 GiB, never evicting. MEASURED.
- The page cache is: hourly page-cache miss share 8.5-27 %, physical disk reads 63-306 GB per hour. MEASURED.
- Who reads from disk (10-19): `ath_seed` 1,163 GB, `cohort_backfill` 773 GB, `counters_rebuild` 505 GB, `pro_trader` 148 GB. `ath_candle_floor` reads 10.65 TB logically but only 44 GB from disk (1.79 TB page-cache hits): it keeps `candles_1m` hot rather than cooling it. MEASURED. INFERRED: about 3.3 TB/day of disk reads through a 23 GB page cache turns it over roughly every 10 minutes, which is why a mint idle for 10 min reads cold.
- Candle tables are small: `candles_1s` 17.2 GiB, `candles_usd_1s` 9.6, `candles_1m` 7.0, `candles_usd_1m` 1.6, `candles_q_1s` 1.1 (36.5 GiB in all, all on the local `default` disk). MEASURED.
- Restart (10-20 06:07Z): the ClickHouse side did not go cold (mark misses 0.9 then 0.03 per query). The extra latency came from 8-9x more chart reads per minute (ring and rooms rebuilt, INFERRED from B), which pushed CPU wait to 9 cores in 06:07. MEASURED.

## 8. Options to cut candle read p99 (ranked, each with the measured cost it targets)

None of these raise a cap.

| # | option | targets (MEASURED cost) | expected effect | label |
|---|---|---|---|---|
| 1 | **Cut the bursts at the source, before ClickHouse.** USD coalescer and S1 dedup (E1 A5: 23 % same-second duplicates), seed polling (A4: median 26 re-reads), and stagger the reseed after an indexer restart. | Slow seconds carry 5x the chart reads (67 vs 12/s) and 4x the running queries. Restart minute 06:07: 9 cores of CPU wait. Both 202 hits were chart bursts. | Fewer threads queued in the burst second, so CPU wait drops. This attacks the main p99 term for S1/S2. | INFERRED effect on measured cause |
| 2 | **Lower `max_threads` for small chart reads to 1 or 2** (1s reads and 1m reads with < 10 parts). Keep 4 only for 1H/1D. | S1/S2 touch 2.4-7 parts and 1-2 granules each, so 4 threads give little parallelism. `chart_1s` CPU wait 3,205 s > its CPU 2,843 s; background `max_threads=1` lanes wait 0.06 s per CPU s. | Fewer runnable threads per burst. Test on staging first: p50 may rise slightly. | INFERRED |
| 3 | **Put lane-less heavy jobs into the background lane.** `trades_marks` INSERT SELECT (no priority, 4 threads), `terminal_holder_flows` (priority 1, 2,739 CPU s, 1.58 TB/day), and the counters/cohort backfills that sweep the page cache. | Worst S p99 minute of 10-19 (401 ms) sat under the 32 s `trades_marks` job. `ath_seed` + `cohort_backfill` + `counters_rebuild` = 2.4 TB/day of disk reads. | Priority 10 lets charts preempt them. Bypassing or limiting their page-cache use keeps candle pages warm. | MEASURED cost, INFERRED fix |
| 4 | **Fewer parts for 1H/1D reads**: a coarser rollup (for example `candles_1h`) or monthly partitions for `candles_1m`/`candles_usd_1m`, plus clamping `from` to the mint's first bar (E1 A3). | SOL 1H: 136-141 parts and 976 K rows for 40 rows at every percentile, 71 ms CPU at p50, 1.1 s CPU wait at p99. USD 1H: 59-63 parts. | Parts and rows fall about 10x for 1H, so less work exposed to waiting. Monthly partitions make the daily lightweight-delete repairs rewrite bigger parts (A7): check before choosing. | MEASURED cost, ESTIMATE effect |
| 5 | **Keep candle pages warm.** Candle tables are 36.5 GiB, the page cache is about 23 GB. Options: enable `use_uncompressed_cache` for chart reads (8 GiB already reserved, 0 used), or stop the big raw-trade sweeps from churning the page cache (see 3). | Reads after 10 min idle: S2 p99 234 vs 92 ms, SOL 1H p99 760 vs 370 ms; page-cache miss 716 KB vs 5 KB per S2 read. | Cold-read tail moves toward warm-read tail. Uncompressed cache costs memory inside the 25.8 GB pod limit (20 GB server cap): size it small. | MEASURED cost, INFERRED fix |
| 6 | **Use the existing profiles with separate users** (`st_interactive` 24 concurrent, `st_background` 4 concurrent) so background work cannot use the chart lane's 56 slots. | No 202 since 10-17 came from ATH lanes. The shared 56 cap is a risk, not a measured cost today. | Isolation of the cap. Low priority on current evidence. | MEASURED (config) |
| 7 | **Smaller index granularity** for `candles_1s`/`candles_usd_1s` (8192 now). | S2 reads 11 K rows for 21 results (531x), S1 100x. But user CPU per read is only 10-17 ms. | Small. Not worth a table rebuild for latency alone. | ESTIMATE |
| 8 | **Look at `candles_q_1s_mv`** on the write side. | 136 ms p50 of the 582 ms insert p50, 2,742 s/day. | Shorter inserts and less insert CPU in the same 4 cores. | MEASURED cost, cause UNKNOWN |

Not recommended on this evidence: raising `max_concurrent_queries_for_user`, raising `concurrent_threads_soft_limit`, or adding projections for 1s reads (1s reads already prune to 2-7 parts and their tail is not work).

## 9. Unknowns

- U1: whether sub-second CFS throttling or plain run-queue wait makes the CPU wait. Settling read: cgroup `cpu.stat` `nr_throttled` on the ClickHouse pod (outside this lane's access).
- U2: why `candles_q_1s_mv` is 2.5x the SOL view. Settling read: its `create_table_query` and a `query_views_log` ProfileEvents diff.
- U3: what drove the 10-19 19:05-19:45Z chart surge (300 mints, one indexer, no restart). Settling read: indexer HTTP logs by route for that window (lane B/E2).
- U4: why S1/S2 reads stopped almost entirely 10-20 06:18-06:29Z while `chart_1m` continued. Out of this lane; noted for lane B.
- U5: whether HTTP response compression is on (URL parameter, not logged).
