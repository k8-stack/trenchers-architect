# Re-verification of the independent ClickHouse review against LIVE prod

Measured 2026-09-30 19:28:00 -> 19:33:35 UTC (ClickHouse `now()`, server clock), user `ops_mcp_ro` via ops MCP `ch_query` (one statement at a time) and `prom_query` / `prom_query_range` on `franktrench-production`. READ-ONLY. Windows: "24 h" = `event_time >= now() - INTERVAL 24 HOUR` (09-29 19:28 -> 09-30 19:28 UTC); "7 d" = `event_date >= today() - 7` or `hour >= now() - INTERVAL 7 DAY`.

Review = `architect/clickhouse-production-architecture-independent-review-2026-09-30.md` (its 24 h window was 09-29 14:00 -> 09-30 14:00 UTC). Earlier audit log = `architect/evidence/clickhouse-2026-09-30/ch-forensics.md` (12:50-13:30 UTC 09-30).

Context that moves numbers between the review's window and mine: (1) the 1 s flush regime ended 09-29 21:00-23:00 UTC, so my 24 h window is almost entirely at the 5 s cadence; (2) the `candles_1m` re-seed finished at 14:39 UTC today; (3) the Code-164 storm stopped at 14:06 UTC today.

---

## a. "94.8 % of trades calls and 98.8 % of trades bytes filter by mint"

**Review:** §1 item 1, §6.4, §13.2; evidence `query-forensics.md` §3.2 (24 h: 57.31 TB trades SELECT bytes, 98.8 % with `mint =`/`mint IN`, 94.8 % of 189,498 calls). Attribution method: regex `mint\s*(=|IN)` over `any(query)` per `normalized_query_hash`, first table = `pulse.trades`, finished + killed, user `trenchers`.

**My SQL (24 h, per family, same method):**
```sql
SELECT now() AS ts, has_mint, count() AS families, sum(calls) AS calls, round(sum(rb)/1e12,3) AS rb_TB, sum(killed) AS killed
FROM (SELECT normalized_query_hash AS h, any(query) AS q, count() AS calls, sum(read_bytes) AS rb, countIf(type != 'QueryFinish') AS killed,
        match(q, 'mint\\s*(=|IN)') AS has_mint
      FROM system.query_log
      WHERE event_time >= now() - INTERVAL 24 HOUR AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select'
        AND user = 'trenchers' AND arrayElement(tables,1) = 'pulse.trades' GROUP BY h)
GROUP BY has_mint ORDER BY has_mint
```
19:28:00 UTC: has_mint=0: 22 families, 7,751 calls, 0.593 TB, 1 killed. has_mint=1: 63 families, 175,354 calls, **49.308 TB**, 2,863 killed. -> **98.81 % of bytes, 95.77 % of calls.**

**Per-row attribution (regex on every query text, not per family), 24 h, 19:28:15 UTC:**
```sql
SELECT now() AS ts, match(query, 'mint\\s*(=|IN)') AS has_mint, count() AS calls, round(sum(read_bytes)/1e12,3) AS rb_TB, round(sum(read_rows)/1e9,2) AS rr_G, sum(result_rows) AS res_rows, countIf(type != 'QueryFinish') AS killed
FROM system.query_log WHERE event_time >= now() - INTERVAL 24 HOUR AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select' AND user = 'trenchers' AND arrayElement(tables,1) = 'pulse.trades' GROUP BY has_mint
```
has_mint=0: 7,748 calls, 0.593 TB, 6.39 G rows, 71.1 M result rows. has_mint=1: 175,317 calls, 49.331 TB, 476.8 G rows, 6.10 M result rows, 2,864 killed. -> 98.81 % bytes. Per-family and per-row methods agree to 0.05 %; the non-mint class is where the bulk exports live (71 M result rows from 0.6 TB).

**7 d, per family, 19:28:24 UTC** (same SQL with `event_date >= today() - 7`): has_mint=0: 44 families, 64,601 calls, 2.75 TB; has_mint=1: 105 families, 1,221,714 calls, **497.57 TB**, 15,275 killed. -> **99.45 % of bytes, 94.98 % of calls.**

**Top families 24 h (19:28:42 UTC)** `GROUP BY normalized_query_hash ORDER BY sum(read_bytes) DESC LIMIT 12`: h1980060604353290175 counter rebuild 21,632 calls / 23.42 TB / 8.37 M rows per call / 2,581 killed (11.9 %) / p95 15.0 s; h11844536446804647096 classifier `GROUP BY mint` (new text, replaces h6915...) 464 / 5.43 TB / 51 M rows per call / p95 34.6 s; h6421796252461947740 min/max slot 5,239 / 4.57 TB; h11405674566686903450 exec-fee bounded 27,663 / 4.38 TB; h9667143818541094294 tape 401 / 2.22 TB / 34.5 M rows per call; h2047730818414740887 min(slot) 2,425 / 2.12 TB; h11105056517820972097 buyers union 17,841 / 1.58 TB; h15715532394523269787 ATH raw 2,074 / 1.17 TB; h12387632361329935540 per-mint traders 1,397 / 0.80 TB; h5121043846851595349 count mint IN + day 465 / 0.54 TB. All twelve carry a mint predicate. Family order is the review's order; the counter-rebuild family is now 47 % of trades bytes on its own (review: 19.45 TB of 57.3 = 34 %).

**Verdict: VERIFIED** (98.81 % in 24 h, 99.45 % in 7 d; calls 95.8 % / 95.0 %). Methodology: identical regex; per-row and per-family attribution give the same share; note the regex counts a query as mint-filtered if the mint predicate is anywhere in the text (subqueries included), which is what the review did too.

**Consequence:** the sort-key argument stands unchanged; the mint-filtered share has if anything risen since the review's window because the classifier and mint-IN families are back.

---

## b. Blob serving: GETs/day, bytes/day, cache hit, request errors, killed-query share, per-GET latency

**Review:** §11.4 "1.72 M AzureGetObject/day; 2.14 TB/day from Azure; lifetime byte hit 81.1 %; 11.8 GB/day written = evicted; 75.6 % of Azure bytes in killed SELECTs (7 d), 77.1 % within the background lane" (`storage-and-data.md` §1.7, `query-forensics.md` §1.5); §24 D1 / §36 "Blob NetworkError 3.09 % of 51.4 M requests in 30 d, 2.35 % in 7 d" (`infra.md` §5, Azure Storage account metrics, NOT ClickHouse); §36 "25 ms per GET" (quoted from AUD §E.6). `infra.md` §5 also states `ReadBufferFromAzureRequestsErrors = 0`.

**My SQL (24 h query-level ProfileEvents, 19:29:00 UTC):**
```sql
SELECT now() AS ts, type, count() AS calls, countIf(ProfileEvents['AzureGetObject'] > 0) AS calls_touching_blob, sum(ProfileEvents['AzureGetObject']) AS azure_gets,
  round(sum(ProfileEvents['ReadBufferFromAzureBytes'])/1e9,1) AS azure_GB, sum(ProfileEvents['ReadBufferFromAzureRequestsErrors']) AS azure_req_errors,
  round(sum(ProfileEvents['ReadBufferFromAzureMicroseconds'])/1e6) AS azure_seconds,
  round(sum(ProfileEvents['ReadBufferFromAzureMicroseconds'])/greatest(sum(ProfileEvents['AzureGetObject']),1)/1000,1) AS ms_per_get,
  round(sum(ProfileEvents['CachedReadBufferReadFromCacheBytes'])/1e9,1) AS cache_hit_GB, round(sum(ProfileEvents['CachedReadBufferReadFromSourceBytes'])/1e9,1) AS cache_miss_GB,
  round(sum(read_bytes)/1e12,2) AS read_TB
FROM system.query_log WHERE event_time >= now() - INTERVAL 24 HOUR AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select' AND user='trenchers' GROUP BY type
```
| outcome | calls | calls touching Blob | AzureGetObject | Azure GB | req errors | Azure seconds | ms per GET | cache hit GB | cache miss GB |
|---|---|---|---|---|---|---|---|---|---|
| finished | 1,546,896 | 14,429 | 317,988 | 394.4 | 0 | 1,345 | 4.2 | 1,257.6 | 394.4 |
| killed | 2,913 | 1,690 | 814,390 | 2,092.6 | 0 | 9,328 | 11.5 | 1,450.3 | 2,092.6 |

24 h totals: **1,132,378 GETs, 2.487 TB from Azure; 84.1 % of Azure bytes (2,092.6 of 2,487.0 GB) and 71.9 % of GETs inside killed queries; 0 `ReadBufferFromAzureRequestsErrors`; cache byte-hit in this window 52.1 %** (2,707.9 hit / 5,194.9 total); per-GET 4.2 ms finished, 11.5 ms killed, 9.4 ms blended.

**My SQL (cumulative server counters, 19:29:24 UTC):**
```sql
SELECT now() AS ts, uptime() AS uptime_s, round(uptime()/86400,2) AS uptime_d, event, value, round(value/(uptime()/86400)) AS per_day FROM system.events
WHERE event IN ('AzureGetObject','ReadBufferFromAzureBytes','ReadBufferFromAzureRequestsErrors','ReadBufferFromAzureMicroseconds','CachedReadBufferReadFromCacheBytes','CachedReadBufferReadFromSourceBytes','CachedReadBufferCacheWriteBytes','FilesystemCacheEvictedBytes','OSReadBytes','OSWriteBytes','SelectQuery','FailedSelectQuery','FailedInsertQuery','InsertedCompactParts','InsertedWideParts','Merge','MergedRows','QueryMemoryLimitExceeded','DuplicatedInsertedBlocks','RejectedInserts') ORDER BY event
```
uptime 35.52 d. AzureGetObject 60,927,458 = **1.715 M/day**; ReadBufferFromAzureBytes 76.21 TB = **2.146 TB/day**; ReadBufferFromAzureMicroseconds 278,785 s -> **4.58 ms per GET lifetime**; `ReadBufferFromAzureRequestsErrors` not present in system.events (= 0); CachedReadBufferReadFromCacheBytes 324.62 TB vs FromSource 76.21 TB -> **lifetime byte hit 81.0 %**; CacheWriteBytes 418.63 GB = EvictedBytes 418.64 GB -> **11.79 GB/day written = evicted**; OSReadBytes 8.60 TB/day; OSWriteBytes 549 GB/day; FailedInsertQuery 6,362 (179/day); RejectedInserts 3; DuplicatedInsertedBlocks 38.

**7 d lane split from `ops.ch_query_shapes_hourly` (19:31:55 UTC), see (f):** Azure bytes total 10,147.8 GB; background timeout 7,813.1 GB = **77.0 %**; all timeouts 7,819.2 GB = 77.1 %; interactive 5.6 GB = 0.055 %.

**Verdicts:**
- GETs/day 1.715 M vs 1.72 M: **VERIFIED**. Azure bytes 2.146 TB/day vs 2.14: **VERIFIED**. Lifetime cache hit 81.0 % vs 81.1 %: **VERIFIED**; the 24 h window is only 52 % because 84 % of today's Azure bytes are in killed background reads that bypass the cache (`read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1`). Cache churn 11.8 GB/day: **VERIFIED**.
- Killed-query share of Azure bytes: 84.1 % (24 h) / 77.0 % (7 d) vs review 75.6-77.1 %: **VERIFIED** (and worse today).
- `ReadBufferFromAzureRequestsErrors = 0`: **VERIFIED**. The **3.09 % NetworkError** figure is an Azure Storage account metric (`infra.md` §5); it is not visible from ClickHouse and I did not re-pull the Azure metric -> **NOT RE-MEASURED**; the ClickHouse side (0 request errors, code 210 NETWORK_ERROR 2-52/day in query_log) is consistent with the review's reading that these are client-side resets retried silently.
- "25 ms per GET" (§36, from AUD §E.6): ClickHouse's own timer says **4.6 ms per GET lifetime, 4.2 ms finished / 11.5 ms killed today -> REFUTED as a ClickHouse-side number**; 23-25 ms is the Azure-side "server latency" average in `infra.md` §5. Methodology difference: `ReadBufferFromAzureMicroseconds` accumulates per read call, and one `AzureGetObject` can be a ranged read served partly from the buffer; Azure's per-transaction latency is a different quantity. The review's §11.4 itself does not make the 25 ms claim; only §36 and the §30 table repeat AUD's figure.

**Consequence:** every Blob figure the review computed itself holds; the only Blob number that does not survive is the 25 ms/GET inherited from AUD, and it is not load-bearing (the argument rests on GET count, egress and the killed-query share).

---

## c. Candle flow: candles_1s_mv -> candles_1m_mv works today

**Review:** §4 / §10 "the 1 s -> 1 m chain already exists; candles_1m_mv fires 38,464 = 38,412 trades inserts + 52 repairs, reads from candles_1s" (`query-forensics.md` §5.4); §19 check 1 "candles_1m matches candles_1s on 9,724/9,724 buckets"; `storage-and-data.md` §4.9 "candles_1m 670 k-1.10 M rows/day, 2-8 parts/day; candles_1s 5.6-8.1 M rows/day, 1-12 parts/day"; §3.6 24 h NewPart candles_1m 39,021 / candles_1s 37,571, merged 21.24 / 14.13 GB; §19 check 12 / §20 "candles_1m_backfill_ledger ends 2026-08-26"; earlier audit log 13:00 UTC: "re-seed seed_version 3 walking backwards 20260826 -> 20251025, 305 days done, ~25 left".

**My SQL, rows and parts per partition (19:30:33 UTC):**
```sql
SELECT now() AS ts, table, partition_id, count() AS parts, sum(rows) AS rows_sum, round(sum(bytes_on_disk)/1e6,1) AS MB, max(modification_time) AS last_mod
FROM system.parts WHERE database='pulse' AND table IN ('candles_1s','candles_1m') AND active AND partition_id >= '20260917' GROUP BY table, partition_id ORDER BY table, partition_id
```
candles_1m 20260917..20260930: rows/day 769 k, 773 k, 760 k, 766 k, 841 k, 842 k, 906 k, 999 k, 804 k, 948 k, 1,078 k, 1,089 k, 1,037 k, 857 k (today, partial); parts per partition 4, 4, 3, 4, 4, 6, 4, 6, 6, 7, 5, 9, 6, 8; 60-86 MB/day. candles_1s same days: 6.07 M, 5.77 M, 5.77 M, 6.22 M, 6.35 M, 6.62 M, 8.10 M, 7.99 M, 5.72 M, 6.83 M, 7.96 M, 8.46 M, 6.95 M, 5.60 M (partial); parts 7, 3, 7, 8, 6, 5, 8, 9, 10, 6, 6, 7, 9, 8; 387-608 MB/day. **Every one of the 28 partitions has `last_mod` within the last 60 s (19:29:37-19:30:32)**: the lightweight-DELETE mutations rewrite every day partition of both rungs continuously (see MutatePart below).

**My SQL, part_log 24 h per rung (19:29:50 UTC):**
```sql
SELECT now() AS ts, table, countIf(event_type='NewPart') AS new_parts, countIf(event_type='MergeParts') AS merge_parts, countIf(event_type='MutatePart') AS mutate_parts, countIf(event_type='RemovePart') AS remove_parts,
  round(sumIf(size_in_bytes, event_type='NewPart')/1e9,2) AS inserted_GB, round(sumIf(size_in_bytes, event_type='MergeParts')/1e9,2) AS merged_GB,
  round(sumIf(size_in_bytes, event_type='MergeParts')/greatest(sumIf(size_in_bytes, event_type='NewPart'),1),1) AS amp, sumIf(rows, event_type='NewPart') AS inserted_rows,
  round(sumIf(rows, event_type='NewPart')/greatest(countIf(event_type='NewPart'),1)) AS rows_per_part, maxIf(duration_ms, event_type='MergeParts') AS max_merge_ms, countIf(error != 0) AS errors
FROM system.part_log WHERE event_time >= now() - INTERVAL 24 HOUR AND database='pulse' AND table IN ('trades','candles_1s','candles_1m','mint_daily','trader_pnl_daily','mint_price_summary','holder_state','watermark','slot_expected','txs_undecodable','transfers') GROUP BY table ORDER BY new_parts DESC
```
| table | NewPart | MergeParts | MutatePart | RemovePart | inserted GB | merged GB | amp | inserted rows | rows/part | max merge ms |
|---|---|---|---|---|---|---|---|---|---|---|
| candles_1m | 26,404 | 7,815 | 37,787 | 71,374 | 2.73 | 10.40 | 3.8 | 35.2 M | 1,334 | 1,065 |
| candles_1s | 25,259 | 7,057 | 9,997 | 42,648 | 1.12 | 8.01 | 7.2 | 13.4 M | 529 | 2,645 |
| mint_price_summary | 25,228 | 10,481 | 0 | 36,277 | 0.23 | 11.81 | 51.6 | 3.8 M | 150 | 330 |
| trades | 25,200 | 5,965 | 0 | 31,780 | 4.72 | 29.46 | 6.2 | 20.26 M | 804 | 22,726 |
| trader_pnl_daily | 25,169 | 7,455 | 0 | 33,358 | 1.37 | 10.29 | 7.5 | 17.4 M | 692 | 2,096 |
| mint_daily | 25,169 | 6,433 | 0 | 32,187 | 1.07 | 5.65 | 5.3 | 3.8 M | 151 | 737 |
| transfers | 18,046 | 4,131 | 0 | 22,127 | 0.59 | 5.64 | 9.6 | 6.9 M | 382 | 1,264 |
| holder_state | 17,561 | 4,939 | 0 | 22,491 | 2.10 | 10.57 | 5.0 | 36.7 M | 2,093 | 5,308 |
| slot_expected | 17,262 | 15,577 | 0 | 32,831 | 0.02 | 14.78 | 701 | 0.32 M | 19 | 647 |
| watermark | 16,971 | 3,394 | 0 | 20,352 | 0.02 | 0.00 | 0.2 | 16,971 | 1 | 47 |
| txs_undecodable | 1,440 | 1,021 | 143,880 | 145,612 | 0.00 | 0.52 | 164 | 2,988 | 2 | 192 |

candles_1s NewPart 25,259 = trades 25,200 + 59 repair inserts; candles_1m 26,404 = 25,259 + ~1,145 re-seed/backfill parts (the re-seed ran until 14:39). One part per rung per trades flush: the chain fires today.

**My SQL, lag check (19:30:46 UTC):**
```sql
SELECT now() AS ts, s.mint, s.trades_10m, s.max_1s, m.max_1m, dateDiff('second', m.max_1m, s.max_1s) AS lag_s, toStartOfMinute(s.max_1s) = m.max_1m AS same_minute_bucket, s.buckets_1s_last_hour, m.buckets_1m_last_hour
FROM (SELECT mint, sum(trades) AS trades_10m, max(ts) AS max_1s, countIf(ts >= now() - INTERVAL 1 HOUR) AS buckets_1s_last_hour FROM pulse.candles_1s WHERE ts >= now() - INTERVAL 1 HOUR GROUP BY mint HAVING max(ts) >= now() - INTERVAL 10 MINUTE ORDER BY trades_10m DESC LIMIT 12) s
LEFT JOIN (SELECT mint, max(ts) AS max_1m, count() AS buckets_1m_last_hour FROM pulse.candles_1m WHERE ts >= now() - INTERVAL 1 HOUR GROUP BY mint) m USING mint ORDER BY trades_10m DESC
```
12 of 12 most-active mints (6.4 k-61 k trades in the last hour): `max(ts)` on candles_1m equals `toStartOfMinute(max(ts) on candles_1s)` for every mint (max_1s 19:30:37-19:30:42, max_1m 19:30:00; one mint quiet since 19:27:36 has max_1m 19:27:00). candles_1m bucket counts in the last hour 52-61 for continuously trading mints. **No lag beyond the current open minute.**

**My SQL, re-seed ledger (19:30:19 UTC):**
```sql
SELECT now() AS ts, seed_version, state, count() AS days, min(day) AS min_day, max(day) AS max_day, max(done_at) AS last_done_at, sum(rows) AS rows_sum FROM pulse.candles_1m_backfill_ledger FINAL GROUP BY seed_version, state ORDER BY seed_version, state
```
| seed_version | state | days | min_day | max_day | last done_at | rows |
|---|---|---|---|---|---|---|
| 0 | done | 5 | 20250921 | 20250925 | 2026-09-22 00:33:41 | 196 |
| 0 | started | 11 | 20250910 | 20250920 | 2026-09-19 23:02:56 | 0 |
| 1 | done | 4 | 20250926 | 20250929 | 2026-09-27 07:31:53 | 83 |
| **3** | **done** | **331** | **20250930** | **20260826** | **2026-09-30 14:39:40** | 44,584,100 |

Plus `query_log` 24 h (19:33:35 UTC): 314 `INSERT INTO pulse.candles_1m_backfill_null SELECT` runs reading 2.31 G rows / 535 GB (the last of them at 14:39).

**Verdict: VERIFIED** that the 1 s -> 1 m chain is live and lag-free (12/12 mints, parts per flush 1:1). Rows/day and parts/day per rung: **VERIFIED** (1 m 0.76-1.09 M rows, 3-9 parts; 1 s 5.6-8.5 M rows, 3-10 parts). Ledger state: the review's "ends 08-26 / no candle day since 08-26 is seeded" is **VERIFIED as of its window and still true** (seed 3 covers 20250930..20260826 only, nothing after 08-26 was ever re-seeded); the earlier audit's "25 days left" is now resolved: **the seed_version 3 re-seed FINISHED at 14:39:40 UTC on 09-30** (331 days done, oldest = 20250930 = the 365 d TTL floor). Also new: the 11 seed-0 `started` days 20250910..20 are stale and will never be closed (they are below the TTL floor).

**Consequence:** the review's fix list stays intact, but the recurring 95-107 TB/day re-seed load and its Blob egress are gone as of this afternoon; the next read-volume day will be the true steady state to benchmark against.

---

## d. MV-chain write amplification / fan-out numbers

**Review (search "amplification", "chain", "fan-out"):** §7 verdict (f) and §8.2 "MV fan-out is 2.84x written rows per trade row (55.6 M for 19.57 M), not 6x"; §14 "part creation is a fan-out product: 37.5 k trades inserts/day x 6 tables"; §11.3 24 h merge amp trades 6.7x, candles_1m 5.2x, candles_1s 14.2x, trader_pnl_daily 13.5x, mint_daily 12.4x, mint_price_summary 56.2x, slot_expected 700x; all pulse ~495 k NewPart / ~254 GB merged for 17.9 GB inserted = 14.2x; steady state ~300 k parts / ~150 GB; §24 D4 "PROP fan-out = 9 parts per flush x 17,280 = 155 k/day; this review's 6 per flush = ~200 k/day at 5 s".

**My numbers (part_log 24 h table in (c), 19:29:50 UTC; cadence query in (h), 19:33:07 UTC):**
- **Parts per trades flush** = 1 + (25,259 + 26,404 + 25,228 + 25,169 + 25,169) / 25,200 = **6.05** (6.00 excluding the re-seed's extra candles_1m parts). VERIFIED "6 parts per flush".
- **Rows fan-out (live lane, last 2 h):** avg written_rows 3,548 per insert for avg 1,287 trade rows (`rows=` in log_comment) = **2.76x** (review 2.84x). VERIFIED.
- **Bytes fan-out on insert (24 h):** MV targets inserted 1.12 + 2.73 + 0.23 + 1.37 + 1.07 = 6.52 GB for 4.72 GB of trades parts = **1.38x**; including merges, the six chain tables wrote 29.46 + 8.01 + 10.40 + 11.81 + 10.29 + 5.65 = **75.6 GB of merge output for 4.72 GB of raw trades inserted (16.0x)**. The review did not state this bytes ratio explicitly; it is consistent with its per-table amps.
- **Merge amplification per table (24 h):** trades **6.2x** (review 6.7), candles_1m **3.8x** (5.2), candles_1s **7.2x** (14.2), trader_pnl_daily **7.5x** (13.5), mint_daily **5.3x** (12.4), mint_price_summary **51.6x** (56.2), slot_expected **701x** (700), txs_undecodable 164x with **143,880 MutatePart/day** (review 142,041). Trades/summary/slot_expected/txs_undecodable: VERIFIED. The four AMT targets are **PARTLY**: 1.4-2.3x lower amplification than the review's window because that window straddled the 1 s regime (parts of 170-320 rows merge more times); at the 5 s cadence today's rows per part are 529-1,334 on the candle rungs.
- Trades NewPart 25,200 in my 24 h (review 37,524 in its 24 h, which included 09-29 14:00-21:00 of the 1 s regime); the steady 5 s rate from `ops.ch_parts_hourly` today is 842 parts/h = **20.2 k/day** (review "steady 17-20 k"). VERIFIED.
- MutatePart: candles_1m 37,787 + candles_1s 9,997 in 24 h (review 29,747 + 8,150): lightweight deletes are still running (120 `DELETE` statements in 24 h, p50 5.8 s, p95 10.0 s vs review 102 / 5.1 s / 8.8 s).

**Verdict: VERIFIED** on parts-per-flush (6), rows fan-out (2.76x vs 2.84x), trades merge amp (6.2 vs 6.7), the small-table pathologies (slot_expected 701x, txs_undecodable 144 k mutate visits/day); **PARTLY** on the AMT-target merge amps, which are lower at the 5 s cadence than in the review's mixed window (the review itself flags the window as a regression window and quotes steady state ~300 k parts / ~150 GB, which today's numbers support).

**Consequence:** D4's arithmetic (parts/day = flushes x 6) is what prod does; nothing here changes the "stop the chain at 1 m" recommendation.

---

## e. Fork / phantom claims

**Review:** §1 item 7, §8.2, §19 check 7 and §24 D5: "3,763 `phantom_finalized` slots open since 09-10, none ever closed; `candle_repair_queue` 13,078 queued (99 % never attempted), 1,479 failed, 85 done; 79-131 fork re-lands/day; ~3,000 rows/day dropped on key collisions; no tombstone mechanism (AMT cannot subtract)". Method for fork rows: same-signature/different-slot pairs on a day partition (`correctness.md` §12), not an RPC skipped-slot set. I did not call RPC and did not re-run the row-level pair scan (a full-partition `GROUP BY signature` on 18 M rows); I re-read the ledgers.

**My SQL, ingest_breaks (19:30:55 UTC):**
```sql
SELECT now() AS ts, kind, status, count() AS n, min(detected_at) AS first_detected, max(detected_at) AS last_detected, max(updated_at) AS last_updated, sum(expected) AS expected_sum, sum(landed) AS landed_sum FROM pulse.ingest_breaks FINAL GROUP BY kind, status ORDER BY kind, status
```
| kind | status | n | first detected | last detected | expected | landed |
|---|---|---|---|---|---|---|
| **phantom_finalized** | **open** | **3,763** | 2026-09-10 05:04:30 | 2026-09-30 05:14:00 | 273,077 | 213,282 |
| recount_delta | open | 960 | 2026-09-10 05:04:30 | 2026-09-30 05:14:00 | 18,355,891 | 12,048,056 |
| slot_missing_rows | open | 141,760 | 2026-09-14 | 2026-09-29 17:55 | 9,095,635 | 8,876,986 |
| slot_missing_rows | resolved / written_off | 3,846 / 3,718 | 09-27 | 09-30 17:46 / 17:51 | 293,122 / 254,880 | 382,128 / 248,321 |
| gap_queue | resolved / written_off / open | 14,803 / 358 / 1 | 09-25 | 09-30 19:26 | | 6,015,793 / 0 / 0 |
| pg_pulse_parity | open | 40 | 09-09 | 09-29 23:28 | 1,284 | 557 |
| candle_fold_parity | open | 13 | 09-12 | 09-22 | 16,803 | 16,950 |
| restart_gap | resolved | 11 | 09-25 | 09-30 14:07 | | 1,722 |
| expected_lost / deploy_discard / gap_queue_scan | open / open / resolved | 1 / 1 / 1 | | | 739 / 0 / 28,406 | |

`phantom_finalized`: **3,763 open, no row in any other status** (identical count to the review and to the 12:50 audit log); the daily judge touched them again at 05:14 UTC today without closing one. `recount_delta` 960 open, same.

**My SQL, candle_repair_queue (19:31:05 UTC):**
```sql
SELECT now() AS ts, reason, state, count() AS n, uniq(mint) AS mints, min(day) AS min_day, max(day) AS max_day, sum(attempts) AS attempts_sum, countIf(attempts = 0) AS never_attempted FROM pulse.candle_repair_queue FINAL GROUP BY reason, state ORDER BY n DESC LIMIT 30
```
queued: phantom_finalized 9,665 (9,578 never attempted), formula_0127 2,075 (2,028), formula_0122 1,079 (1,062), fork_reinclusion 316 (310) = **13,135 queued, 12,978 = 98.8 % never attempted**; failed: phantom_finalized 1,325, fork_reinclusion 186, formula_0127 25, formula_0122 7 = **1,543 failed**; done: phantom_finalized **85** (all day 20260927). Review: 13,078 / 1,479 / 85. Queue grew by 57 queued and 64 failed since; 0 new done.

**My SQL, slot_shortfall (19:31:14 UTC):** `SELECT count(), uniq(slot), min(updated_at), max(updated_at) FROM pulse.slot_shortfall FINAL UNION ALL ... slot_shortfall_judged` -> 1 row each, both last written **2026-09-19 08:19 / 08:27**: dead ledgers, nothing has been judged since 09-19.

**Tombstone mechanism (19:30:09 UTC):** `SELECT name FROM system.columns WHERE database='pulse' AND table='trades' AND (name LIKE '%delet%' OR name LIKE '%tomb%' OR name LIKE '%exists%' OR name LIKE '%version%' OR name LIKE '%ingest%')` -> only `ingest_time`. **No `is_deleted`, no `_row_exists` column, no version column on `pulse.trades`**; `ReplacingMergeTree(block_time)` per the audit log. Count of tombstoned trade rows = 0 by construction (none expected, none found).

**Verdict: VERIFIED** (3,763 open phantom slots, 0 ever closed, still growing at the daily judge; repair queue 13.1 k queued / 98.8 % never attempted / 1.5 k failed / 85 done; no tombstone path; slot_shortfall judge dead since 09-19). The per-day fork re-land count (79-131) and the ~3,000/day key-collision drops were **not re-measured** (row-level partition scans).

**Consequence:** D5 (gate on Confirmed at ingest) is argued from a loop that, 6 hours after the review, has still closed nothing; the evidence is unchanged.

---

## f. Read amplification, timeouts/day, killed bytes, lane split, SELECT latency

**Review:** §6.1 24 h: finished SELECT 1,473,863 / 668.9 G rows / 51.30 TB / 147.1 M result rows -> 4,547 rows per result row, 2,179 bytes per result byte; killed 2,917 reading 15.69 TB = 23.4 % of SELECT bytes; p50/p95/p99 7 / 129 / 948 ms exact; INSERT 284,644, 1,263 M written (re-seed day); ALTER 6,432; DELETE 102 at 5.1 / 8.8 / 10.1 s. §6.2 7 d lane split: background 89.9 % of bytes, killed background = 77.1 % of Azure bytes, interactive 0.05 % of Azure bytes. §6.3 Code 159 = 14,174 in 7 d (1,578-2,445/day), p50 15 s since 09-26; Code 164 8,506 bursty; codes 202/252 never.

**My SQL (24 h by type/kind, 19:31:24 UTC):**
```sql
SELECT now() AS ts, type, query_kind, count() AS n, round(sum(read_rows)/1e9,2) AS rr_G, round(sum(read_bytes)/1e12,2) AS rb_TB, sum(result_rows) AS res_rows, round(sum(result_bytes)/1e9,2) AS res_GB, sum(written_rows) AS wr,
  round(sum(read_rows)/greatest(sum(result_rows),1)) AS rows_amp, round(sum(read_bytes)/greatest(sum(result_bytes),1)) AS bytes_amp,
  quantileExact(0.5)(query_duration_ms) AS p50, quantileExact(0.95)(query_duration_ms) AS p95, quantileExact(0.99)(query_duration_ms) AS p99, max(memory_usage) AS mem_max
FROM system.query_log WHERE event_time >= now() - INTERVAL 24 HOUR AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind IN ('Select','Insert','Alter','Delete') GROUP BY type, query_kind ORDER BY type, n DESC
```
| type / kind | n | read rows | read bytes | result rows | result bytes | rows amp | bytes amp | p50 / p95 / p99 ms | mem max |
|---|---|---|---|---|---|---|---|---|---|
| finished Select | **1,547,376** (17.9/s) | 527.4 G | **44.50 TB** | 144.67 M | 23.22 GB | **3,645** | **1,916** | **6 / 88 / 831** | 2.96 GB |
| killed Select (ExceptionWhileProcessing) | **2,916** | 129.5 G | **16.49 TB** | 0 | 0 | | | 15,001 / 60,030 / 60,110 | 4.00 GB |
| rejected Select (ExceptionBeforeStart) | 6,880 | 0 | 0 | | | | | | |
| finished Insert | 270,238 | 8.77 G | 2.23 TB | | | | | 2 / 66 / 94 | 1.41 GB |
| finished Alter | 6,267 | | | | | | | 23 / 977 / 1,228 | |
| finished Delete (lightweight) | 120 | | | | | | | 5,809 / 10,027 / 12,326 | |

Killed SELECTs read 16.49 TB = **27.0 % of all SELECT bytes** (16.49 / 60.99). Written rows 908 M (re-seed still in the window until 14:39).

**My SQL (7 d exceptions by day, 19:32:10 UTC):**
```sql
SELECT now() AS ts, event_date, countIf(exception_code = 159) AS c159_timeout, round(sumIf(read_bytes, exception_code = 159)/1e12,2) AS c159_TB, round(sumIf(ProfileEvents['ReadBufferFromAzureBytes'], exception_code = 159)/1e9) AS c159_azure_GB, quantileIf(0.5)(query_duration_ms, exception_code = 159) AS c159_p50_ms, countIf(exception_code = 164) AS c164_readonly, countIf(exception_code = 158) AS c158_rows, countIf(exception_code = 307) AS c307_bytes, countIf(exception_code = 241) AS c241_mem, countIf(exception_code = 394) AS c394_cancel, countIf(exception_code = 210) AS c210_net, countIf(exception_code NOT IN (159,164,158,307,241,394,210)) AS other
FROM system.query_log WHERE event_date >= today() - 7 AND type IN ('ExceptionWhileProcessing','ExceptionBeforeStart') GROUP BY event_date ORDER BY event_date
```
| day | 159 timeouts / TB / Azure GB / p50 | 164 | 158 | 307 | 241 | 394 | 210 |
|---|---|---|---|---|---|---|---|
| 09-24 | 1,670 / 6.97 / 340 / 11.0 s | 0 | 28 | 6 | 40 | 11 | 9 |
| 09-25 | 1,902 / 8.17 / 567 / 12.0 s | 246 | 64 | 22 | 136 | 11 | 2 |
| 09-26 | 2,143 / 9.74 / 669 / 15.0 s | 544 | 228 | 49 | 223 | 17 | 4 |
| 09-27 | 2,346 / 10.13 / 1,154 / 15.0 s | 505 | 153 | 75 | 50 | 16 | 7 |
| 09-28 | 2,091 / 10.30 / 1,637 / 15.0 s | 0 | 75 | 46 | 0 | 21 | 52 |
| 09-29 | 2,445 / 13.23 / 1,854 / 15.0 s | 2,160 | 156 | 79 | 2 | 34 | 2 |
| 09-30 (19.5 h) | **2,218 / 12.45 / 1,586 / 15.0 s** | **5,080** | 64 | 49 | 2 | 12 | 2 |
7 d total Code 159 = **14,815** (review 14,174 over 6.6 d; per-day numbers identical for 09-24..29). Code 164 on 09-30 = 5,080 for the whole day vs the review's 5,051 in 14 h: **last Code 164 at 2026-09-30 14:06:42 UTC** (`SELECT max(event_time) ... exception_code = 164`), i.e. the `transfers_backfill` walker storm stopped ~4 h after the review's window.

**My SQL (7 d lane split from `ops.ch_query_shapes_hourly`, 19:31:55 UTC):**
```sql
SELECT now() AS ts, lane, outcome, sum(calls) AS calls, round(sum(read_bytes)/1e12,2) AS rb_TB, round(sum(read_rows)/1e9,1) AS rr_G, sum(result_rows) AS res_rows, round(sum(azure_bytes)/1e9,1) AS azure_GB, sum(azure_get) AS azure_gets, round(sum(duration_ms_sum)/1e3/3600,1) AS wall_hours
FROM ops.ch_query_shapes_hourly WHERE hour >= now() - INTERVAL 7 DAY AND query_kind = 'Select' GROUP BY lane, outcome ORDER BY rb_TB DESC LIMIT 30
```
| lane | outcome | calls | read TB | Azure GB | AzureGetObject | wall h |
|---|---|---|---|---|---|---|
| background | finished | 8,324,341 | 453.69 | 2,285.4 | 2,376,026 | 207.5 |
| background | timeout | 14,630 | 68.65 | **7,813.1** | 5,359,546 | 73.2 |
| interactive | finished | 1,928,274 | 31.68 | 2.0 | 5,412 | 7.0 |
| unlaned | finished | 775,521 | 24.62 | 0.5 | 1,031 | 7.0 |
| ops | finished | 3,437 | 3.45 | 6.4 | 9,425 | 0.9 |
| interactive | timeout | 378 | 2.63 | 3.6 | 2,155 | 0.7 |
| background | memory / read_limit / cancelled / error | 459 / 573 / 54 / 2 | 0.68 / 0.39 / 0.01 / 0 | 31.1 / 3.2 / 0 / 0 | | |
| interactive | read_limit / cancelled / error | 551 / 68 / 11 | 0.16 / 0.04 / 0.09 | 0 | | |
| unlaned | error | 8,611 | 0 | 0 | | |
| ops | timeout / memory / error | 28 / 12 / 278 | 0.64 / 0.10 / 0 | 2.5 / 0 / 0 | | |
Totals: 586.8 TB SELECT bytes in 7 d (83.8 TB/day incl. the two re-seed days); background all outcomes 523.4 TB = **89.2 %**; Azure 10,147.8 GB, of which background timeouts 7,813.1 GB = **77.0 %** (all timeouts 77.1 %); interactive 5.6 GB = **0.055 %**; interactive timeouts 378, background timeouts 14,630 (the `ops` lane is the MCP user, 3.45 TB = 0.6 %).

**Prometheus (19:31:43 / 19:31:55 UTC):** `max_over_time(ClickHouseMetrics_MemoryTracking[24h])` = 9.73 GB; `[7d]` = **18.99 GB** vs `max_server_memory_usage` 18.63 GiB = 20.0 GB -> **95 %** (review §1 item 9 "peaks at 95 % of the 20 GB cap": VERIFIED as a 7 d peak; today's peak is 49 %). `avg_over_time(rate(container_cpu_usage_seconds_total{pod="clickhouse-0"}[5m])[24h:1m])` = 1.25 cores (review 1.43 avg / 2.28 p95 in §23 R15).

**Verdicts:** rows amplification **3,645** vs 4,547 and bytes 1,916 vs 2,179: **PARTLY** (same order, 20 % lower now that the re-seed's `INSERT SELECT` reads and the classifier's day scans are lighter; the review's own day-to-day range 56-98 TiB covers it). Killed share 27.0 % vs 23.4 %: **VERIFIED** (worse). Timeouts/day 2,091-2,445 (2,218 today): **VERIFIED**; 7 d count 14,815 vs 14,174: VERIFIED (window length). Lane split 89.2 % / 77.0 % / 0.055 %: **VERIFIED** (89.9 / 77.1 / 0.05). SELECT p50/p95/p99 **6 / 88 / 831 ms** vs 7 / 129 / 948: **VERIFIED within the review's stated day range** (p95 56-619 ms); today is a quiet day. Codes 202/252: 0 in "other" bucket breakdown, consistent. Code 164 storm: **VERIFIED and now over** (last 14:06:42 UTC).

**Consequence:** the workload is 10-20 % lighter than the review's 24 h window (re-seed gone, quiet 09-30), and every ratio the review builds on (mint share, killed share, lane skew) is the same or worse.

---

## g. Disk: used/total, 7 d growth, sdb busy, parts totals

**Review:** §3 / §11.1 "P20 503.65 GiB, 252.24 GiB used (50.1 %)"; §11.2 "local disk growth 4.16 GB/day (14 d), 4.88 (7 d), 5.55 (last 4 d)"; §1 item 9 / §11.5 "disk 65 % avg / 87 % p95 busy, 42-47 % of samples above the 150 MB/s cap"; §11.1 Blob 175.8 GiB (trades 138.44 GiB / 1,365 parts / 451 partitions; transfers 37.38 GiB / 1,936 parts / 859 partitions); `storage-and-data.md` §1.7 PartsActive 7,225 / PartsOutdated 4,757 (server-wide incl. system).

**PromQL (19:29:00 UTC):** `kubelet_volume_stats_used_bytes{persistentvolumeclaim="clickhouse-data-clickhouse-0"} / kubelet_volume_stats_capacity_bytes{...}` = **0.5059**. `prom_query_range` of `kubelet_volume_stats_used_bytes{...}` sinceMinutes 10080 step 21600: 239.57 GB (09-23 19:28) -> 245.69 (09-25 19:28) -> 252.48 (09-26 19:28) -> 257.12 (09-27) -> 263.18 (09-28) -> 269.09 (09-29) -> **273.59 GB (09-30 19:28)**. 7 d delta +34.02 GB = **4.86 GB/day**; last 4 d +21.11 GB = **5.28 GB/day**.

**ClickHouse (19:32:45 UTC):** `SELECT name, total_space, free_space, type FROM system.disks` -> default Local **503.65 GiB total, 254.84 GiB used = 50.6 %**; blob / blob_cached ObjectStorage (unbounded).

**PromQL disk busy, device sdb on 10.224.1.38:9100 (19:29:24 UTC):**
- `avg_over_time((rate(node_disk_io_time_seconds_total{instance="10.224.1.38:9100",device="sdb"}[5m]))[24h:1m])` = **0.589** (58.9 % busy avg)
- `quantile_over_time(0.95, (rate(node_disk_io_time_seconds_total{...}[5m]))[24h:1m])` = **0.851** (85.1 % p95)
- `avg_over_time((rate(node_disk_read_bytes_total{...}[5m]))[24h:1m]) / 1e6` = **148.7 MB/s average read**
- `count_over_time((rate(node_disk_read_bytes_total{...}[5m]) + rate(node_disk_written_bytes_total{...}[5m]) > 150e6)[24h:1m]) / count_over_time((rate(node_disk_read_bytes_total{...}[5m]))[24h:1m])` = **0.449** (44.9 % of minutes above the P20 150 MB/s cap)
- (the raw 5-min series shows 0.35-0.55 busy 00:00-13:00 UTC and 0.65-0.92 from 14:00 onward, i.e. the re-seed's last hours and the evening peak)

**Parts (19:32:53 UTC):**
```sql
SELECT now() AS ts, if(table IN ('trades','transfers','candles_1s','candles_1m'), table, 'other_pulse') AS tbl, disk_name, active, count() AS parts, round(sum(bytes_on_disk)/1024/1024/1024,2) AS GiB, round(sum(rows)/1e6,1) AS rows_M, uniq(partition_id) AS partitions FROM system.parts WHERE database='pulse' GROUP BY tbl, disk_name, active ORDER BY tbl, disk_name, active
```
| table | disk | active | parts | GiB | rows M | partitions |
|---|---|---|---|---|---|---|
| trades | default | 1 | **295** | **146.00** | 894.1 | 56 |
| trades | blob | 1 | **1,365** | **138.44** | 870.0 | **451** |
| trades | default | 0 | 134 | 0.11 | 0.5 | 1 |
| transfers | blob | 1 | 1,945 | 37.38 | 372.1 | 859 |
| transfers | default | 1 / 0 | 97 / 127 | 1.49 / 0.05 | 17.7 / 0.6 | 30 / 2 |
| candles_1s | default | 1 / 0 | 162 / **306** | 13.11 / 13.16 | 196.3 / 197.1 | 31 |
| candles_1m | default | 1 / 0 | 631 / **760** | 4.76 / 4.78 | 69.9 / 70.1 | **366** |
| other pulse | default | 1 / 0 | 573 / 3,511 | 29.44 / 1.04 | 386.1 / 21.3 | 82 / 12 |
pulse active parts **5,068**, inactive 4,838 (the candle rungs hold as many inactive as active parts: every lightweight-DELETE mutation leaves a hard-linked outdated copy, 13.2 + 4.8 GiB of them). `system.tables` (19:33:35 UTC): trades **1,764,042,677 rows, 284.44 GiB, 173.1 B/row** (review 1.7587 B / 283.36 GiB / 173 B/row).

**Verdict: VERIFIED.** Used 50.6 % vs 50.1 % (+2.6 GiB in 5.5 h); growth 4.86 GB/day (7 d) vs 4.88 and 5.28 (4 d) vs 5.55; busy 58.9 % avg / 85.1 % p95 vs 65 % / 87 %; 44.9 % of minutes over the cap vs 42-47 %; Blob 1,365 parts / 451 partitions / 138.44 GiB and transfers 1,945 (review 1,936-1,940) / 859 / 37.38 GiB identical; hot trades 295 parts / 146.0 GiB (review 300 / 144.92). The dust-part size histogram was not re-run (same part inventory, no reason to expect change).

**Consequence:** P20 stays the saturated resource even on a quiet day (85 % p95 busy at 149 MB/s average read); the review's P30/PSSD-v2 timing holds.

---

## h. Trades insert cadence now and parts/day for trades (3 d)

**Review:** §8.2 "p50 gap 4.99 s (last 2 h); 4.9 s -> 4.27 s -> 1.0-1.35 s from 09-26 16:00 to 09-29 20:59 -> 4.0-4.5 s"; `query-forensics.md` §5.3 "n = 1,740 gaps, p10 1.34 s, p25 3.56 s, p50 4.99 s, p75 5.01 s, p90 5.02 s, p99 5.14 s, mean 4.13 s"; §14 "trades NewPart 740/h -> ~3,150/h -> ~850/h"; `storage-and-data.md` §3.8 09-27 76,667 / 09-28 76,609 / 09-29 70,037 trades NewPart. Earlier audit log 13:25 UTC: "p50 5.00 s, 82 % of gaps > 4.5 s, avg 2,763 rows/insert, ~17.3 k inserts/day".

**My SQL (last 2 h, live lane only, 19:33:07 UTC):**
```sql
SELECT now() AS ts, count() AS gaps, round(quantile(0.1)(gap_ms)/1000,2) AS p10_s, round(quantile(0.25)(gap_ms)/1000,2) AS p25_s, round(quantile(0.5)(gap_ms)/1000,2) AS p50_s, round(quantile(0.75)(gap_ms)/1000,2) AS p75_s, round(quantile(0.9)(gap_ms)/1000,2) AS p90_s, round(quantile(0.99)(gap_ms)/1000,2) AS p99_s, round(max(gap_ms)/1000,2) AS max_s, round(avg(gap_ms)/1000,2) AS mean_s, round(avg(wr)) AS avg_written_rows, round(avg(lc_rows)) AS avg_trade_rows, round(countIf(gap_ms > 4500)/count()*100,1) AS pct_gaps_over_4p5s
FROM (SELECT t, wr, lc_rows, dateDiff('millisecond', lagInFrame(t) OVER (ORDER BY t), t) AS gap_ms, row_number() OVER (ORDER BY t) AS rn
      FROM (SELECT event_time_microseconds AS t, written_rows AS wr, toUInt64OrZero(extract(log_comment,'rows=([0-9]+)')) AS lc_rows FROM system.query_log
            WHERE event_time >= now() - INTERVAL 2 HOUR AND type='QueryFinish' AND query_kind='Insert' AND match(query, '^INSERT INTO trades[ (]') AND log_comment LIKE '%lane=live%'))
WHERE rn > 1
```
1,570 gaps (785/h = 18.8 k/day): **p10 2.81 s, p25 4.97 s, p50 5.00 s, p75 5.01 s, p90 5.03 s, p99 5.14 s, max 6.00 s, mean 4.58 s; 85.4 % of gaps > 4.5 s; avg 1,287 trade rows / 3,548 written rows per insert.** (Difference from the review's p10 1.34 s / mean 4.13 s: I filtered to `lane=live`, the review included the mixed/heal lanes that interleave.)

**My SQL (`ops.ch_parts_hourly`, 19:33:19 UTC):**
```sql
SELECT now() AS ts, toDate(hour) AS d, sumIf(events, event_type='NewPart') AS new_parts, round(sumIf(rows, event_type='NewPart')/greatest(sumIf(events, event_type='NewPart'),1)) AS rows_per_part, sumIf(events, event_type='MergeParts') AS merges, round(sumIf(bytes, event_type='MergeParts')/1024/1024/1024,1) AS merged_GiB, round(sumIf(bytes, event_type='NewPart')/1024/1024/1024,2) AS inserted_GiB, uniq(hour) AS hours_covered FROM ops.ch_parts_hourly WHERE table='trades' AND hour >= today() - 3 GROUP BY d ORDER BY d
```
| day | trades NewPart | rows/part | merges | merged GiB | inserted GiB | hours |
|---|---|---|---|---|---|---|
| 09-27 | **76,667** | 234 | 26,834 | 40.6 | 3.82 | 24 |
| 09-28 | **76,609** | 263 | 24,022 | 43.2 | 4.29 | 24 |
| 09-29 | **70,037** | 260 | 21,829 | 36.4 | 4.01 | 24 |
| 09-30 | **16,003** (19 h -> 20.2 k/day pace, 842/h) | **963** | 3,375 | 19.8 | 3.31 | 19 |

**Verdict: VERIFIED** (5.00 s p50 cadence in force; 09-27..29 part counts identical to the review's; today's pace 20.2 k parts/day at ~960 rows/part = the "~850/h" the review states for after the fix; merges/day 3.4 k vs 22-27 k in the regression).

**Consequence:** the batch-age regression is over and stayed over for 22 h; the review's "no alert on parts/day" gap remains (nothing would have caught a relapse).

---

## i. Other hard numbers in §6-§8 checked cheaply, and what I skipped

Checked (timestamps as above):
- §6.1 INSERT count 284,644/day -> today 270,238 (re-seed tail + 5 s cadence): VERIFIED order. ALTER 6,432 -> **6,267/24 h**, of which ALTER UPDATE (txs_undecodable redrive lock) **5,975**, DROP PARTITION **314** (candles_1m re-seed; the review's "101/day average" is the 7 d mean, today was a full re-seed day), MODIFY QUERY 0: VERIFIED. Lightweight DELETE 102 -> **120/24 h at p50 5.8 s / p95 10.0 s**: VERIFIED (and not "0 on 4 of 7 days" any more: they ran today).
- §6.3 Code 164 "fails 100 % when it runs, 7,236 calls in 20 h": 7,240 in 09-29+09-30, **stopped 14:06:42 UTC 09-30**: VERIFIED as of the review, no longer active.
- §8.2 "MV fan-out 2.84x, candles_1s_mv slowest link": rows fan-out 2.76x today: VERIFIED. Insert p50 64 ms / p95 106 ms -> Insert (all tables) p95 66 ms today; trades-only latency not re-split.
- §8.2 "failed inserts: `FailedInsertQuery` 6,362 in 35 d": counter still **6,362** at 35.52 d uptime -> **0 failed inserts in the last ~5.5 h** (and `RejectedInserts` 3, `DuplicatedInsertedBlocks` 38 unchanged): consistent, the ~180/day rate is bursty.
- §11.1 trades 173 B/row, 283.36 GiB, 1.7587 G rows -> 173.1 B/row, 284.44 GiB, 1.7640 G rows: VERIFIED.
- §1 item 9 memory peak 95 % of cap: 7 d max 18.99 GB / 20.0 GB = 95 %: VERIFIED (24 h max 9.73 GB).
- §14 `watermark` 16.5 k inserts/day: **16,971 NewPart/24 h**: VERIFIED. `slot_expected` 700x: 701x: VERIFIED. `txs_undecodable` 142 k MutatePart/day: 143,880: VERIFIED.

Skipped (not cheap read-only, or not in ClickHouse):
- Azure Storage NetworkError 3.09 % / 2.35 % (Azure Monitor metric, `infra.md` §5): not re-pulled; only the ClickHouse-side zero-error counter checked.
- Row-level correctness re-checks (§19 checks 1-6, 8-15): 1 m vs 1 s bucket parity, fork re-land pairs per day, key-collision drops, holder_state duplicate ratio, mint_daily/trader_pnl vs raw: each needs a full-partition scan of 6-18 M rows or a `uniqExact` over 160 M rows.
- Blob dust histogram (§11.4: 1,067 of 1,365 parts < 10 MiB, 384 dust partitions): part inventory (1,365 parts / 451 partitions) is unchanged so the histogram cannot have moved; not re-run.
- EXPLAIN index tests (§13.1) and every ft-1 benchmark (§13.4, T1/T3/T4): out of scope for prod re-verification.
- Rollup-gate refusal counters (§24 D11: 42 % refused, `gate_closed` 314,865 + `zero_flag_off` 204,702): Prometheus metric names not known to me; not attempted.
- Column-size shares (§11.1 signature 50.55 %): `system.columns` whole-table sum is cheap but was not re-run; the 12:50 audit log already reproduced it (50.6 % / 19.3 %).
- Indexer-side counters (§8.2: 5.70 M dropped rows, 438,684 saturation events, 12,462 failed inserts in 7 d): Prometheus metric names not looked up.

---

## Summary table

| claim | review number | my number (UTC 09-30) | verdict |
|---|---|---|---|
| a. trades bytes with mint filter (24 h) | 98.8 % of 57.31 TB; 94.8 % of calls | 98.81 % of 49.92 TB; 95.77 % of calls (19:28:00); per-row 98.81 % (19:28:15) | VERIFIED |
| a. same, 7 d | (not stated) | 99.45 % of 500.3 TB; 94.98 % of calls (19:28:24) | VERIFIED (higher) |
| a. top family = counter rebuild h1980... | 17,596 calls / 19.45 TB / 12.5 % killed | 21,632 / 23.42 TB / 11.9 % killed / p95 15.0 s (19:28:42) | VERIFIED |
| b. AzureGetObject/day | 1.72 M | 1.715 M lifetime (19:29:24); 1.13 M in last 24 h (19:29:00) | VERIFIED |
| b. Azure bytes/day | 2.14 TB | 2.146 TB lifetime; 2.49 TB last 24 h | VERIFIED |
| b. cache byte-hit | 81.1 % lifetime | 81.0 % lifetime; 52.1 % in last 24 h | VERIFIED |
| b. cache churn | 11.8 GB/day written = evicted | 11.79 GB/day = 11.79 | VERIFIED |
| b. Azure bytes inside killed queries | 75.6 % (7 d), 77.1 % background | 84.1 % (24 h); 77.0 % background timeouts (7 d, shapes_hourly) | VERIFIED (worse) |
| b. interactive share of Azure bytes | 0.05 % | 0.055 % (7 d) | VERIFIED |
| b. ReadBufferFromAzureRequestsErrors | 0 | 0 (absent from system.events; 0 in 24 h ProfileEvents) | VERIFIED |
| b. Blob NetworkError 3.09 % (Azure metric) | 3.09 % of 51.4 M / 30 d | not re-measurable from ClickHouse | NOT RE-MEASURED |
| b. per-GET latency | "25 ms per GET" (§36, from AUD) | 4.58 ms lifetime; 4.2 ms finished / 11.5 ms killed (24 h) | REFUTED as CH-side; 23-25 ms is Azure server latency |
| c. candles_1m rows/day, parts/day | 670 k-1.10 M, 2-8 parts | 760 k-1.09 M, 3-9 parts (19:30:33) | VERIFIED |
| c. candles_1s rows/day, parts/day | 5.6-8.1 M, 1-12 parts | 5.6-8.5 M, 3-10 parts | VERIFIED |
| c. 1 m chained from 1 s, one part per flush | 38,464 fires per 38,412 inserts | candles_1m NewPart 26,404 vs trades 25,200 (+1,145 re-seed parts); candles_1s 25,259 (19:29:50) | VERIFIED |
| c. 1 m lags 1 s? | matches 9,724/9,724 buckets | 12/12 sample mints same-minute bucket, lag 0 (19:30:46) | VERIFIED (no lag) |
| c. candles_1m re-seed ledger | ends 08-26; audit log: 305/330 days done, ~25 left | seed 3 `done` 331 days 20250930..20260826, last 14:39:40 UTC = FINISHED; nothing after 08-26 ever seeded (19:30:19) | VERIFIED + FINISHED |
| d. parts per trades flush | 6 (trades + 5 MV targets) | 6.05 | VERIFIED |
| d. rows fan-out per trade row | 2.84x | 2.76x (live lane, 2 h) | VERIFIED |
| d. merge amp trades | 6.7x | 6.2x | VERIFIED |
| d. merge amp candles_1s / 1m / pnl / daily / summary | 14.2 / 5.2 / 13.5 / 12.4 / 56.2x | 7.2 / 3.8 / 7.5 / 5.3 / 51.6x | PARTLY (lower at 5 s cadence) |
| d. slot_expected / txs_undecodable | 700x / 142,041 MutatePart | 701x / 143,880 | VERIFIED |
| d. chain merge bytes vs trades inserted | (per-table only) | 75.6 GB merged for 4.72 GB raw (16.0x); MV insert bytes 1.38x | new number, consistent |
| e. phantom_finalized open / closed | 3,763 / 0 since 09-10 | 3,763 / 0, judge touched 05:14 today (19:30:55) | VERIFIED |
| e. candle_repair_queue queued / never attempted / failed / done | 13,078 / 99 % / 1,479 / 85 | 13,135 / 98.8 % / 1,543 / 85 (19:31:05) | VERIFIED |
| e. slot_shortfall judge | (dead) | 1 row each, last 09-19 08:27 (19:31:14) | VERIFIED |
| e. tombstone on trades | none (AMT cannot subtract) | no is_deleted / _row_exists column (19:30:09) | VERIFIED |
| f. rows read per result row | 4,547 | 3,645 (19:31:24) | PARTLY (lighter day) |
| f. bytes read per result byte | 2,179 | 1,916 | PARTLY |
| f. killed SELECTs/day and their bytes | 2,917 / 15.69 TB = 23.4 % | 2,916 / 16.49 TB = 27.0 % | VERIFIED |
| f. Code 159 timeouts/day | 1,578-2,445; 14,174 in 6.6 d | 1,670-2,445; 2,218 today; 14,815 in 7 d (19:32:10) | VERIFIED |
| f. Code 164 storm | 7,236 in 20 h, 100 % fail | 7,240; last at 14:06:42 UTC 09-30 (19:33:35) | VERIFIED, now stopped |
| f. background share of SELECT bytes (7 d) | 89.9 % | 89.2 % (19:31:55) | VERIFIED |
| f. SELECT p50 / p95 / p99 | 7 / 129 / 948 ms (day range 56-619) | 6 / 88 / 831 ms exact | VERIFIED (in range) |
| f. MemoryTracking peak vs 20 GB cap | 95 % | 18.99 GB / 20.0 GB = 95 % (7 d); 9.73 GB (24 h) | VERIFIED |
| g. disk used | 252.24 / 503.65 GiB = 50.1 % | 254.84 / 503.65 GiB = 50.6 %; kubelet 50.59 % (19:29:00, 19:32:45) | VERIFIED |
| g. growth | 4.88 GB/day (7 d), 5.55 (4 d) | 4.86 GB/day (7 d), 5.28 (4 d) | VERIFIED |
| g. sdb busy avg / p95 | 65 % / 87 % | 58.9 % / 85.1 % (24 h, 19:29:24) | VERIFIED |
| g. samples over 150 MB/s | 42-47 % | 44.9 % of minutes | VERIFIED |
| g. trades hot / Blob parts | 300 / 1,365 parts; 144.92 / 138.44 GiB | 295 / 1,365; 146.00 / 138.44 GiB; 451 Blob partitions (19:32:53) | VERIFIED |
| g. trades rows / size / B per row | 1.7587 G / 283.36 GiB / 173 | 1.7640 G / 284.44 GiB / 173.1 | VERIFIED |
| h. live insert gap p50 | 4.99-5.00 s | 5.00 s; 85.4 % of gaps > 4.5 s; 1,287 rows/insert (19:33:07) | VERIFIED |
| h. trades parts/day 09-27 / 28 / 29 | 76,667 / 76,609 / 70,037 | 76,667 / 76,609 / 70,037; today 20.2 k/day pace at 963 rows/part (19:33:19) | VERIFIED |
| i. ALTER UPDATE/day (txs_undecodable) | ~6,400-6,700 | 5,975 (24 h) | VERIFIED (order) |
| i. lightweight DELETE/day, p50 | 102 (0 on 4 of 7 days), 5.1 s | 120, 5.8 s | VERIFIED (running today) |
| i. watermark inserts/day | 16,536 | 16,971 | VERIFIED |
| i. FailedInsertQuery counter | 6,362 in 35.3 d | 6,362 in 35.52 d (no new failures) | VERIFIED |

Net: 44 line items re-measured; 38 VERIFIED, 4 PARTLY (all four are the same direction and explained by the 5 s cadence / quiet day), 1 REFUTED (the 25 ms per GET inherited from AUD, not load-bearing), 1 NOT RE-MEASURED (Azure-side NetworkError). Two state changes since the review: the candles_1m re-seed finished at 14:39 UTC and the Code-164 walker storm stopped at 14:06 UTC on 09-30.
