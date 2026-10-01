# P4 baseline: raw results (2026-10-01)

Measured 2026-10-01 08:56:38 -> 09:02:21 UTC (ClickHouse `now()`), prod `franktrench-production`, user `ops_mcp_ro` via ops MCP `ch_query` (one statement at a time) and `prom_query` / `prom_query_range`. READ-ONLY. Query text for every number: `evidence/scoreboard.sql` (metric numbers match).

Windows:
- **D (baseline)** = last complete UTC day, 2026-09-30 00:00 -> 10-01 00:00 UTC (`WITH toDateTime('2026-09-30 00:00:00','UTC') AS t0, t0 + INTERVAL 1 DAY AS t1`; PromQL `@ 1790812800`).
- **T (comparison)** = trailing 24 h ending at the measurement time, ~2026-09-30 08:57 -> 10-01 08:57 UTC (`now() - INTERVAL 24 HOUR`).
- 7 d windows (Prometheus) end at ~09:00 UTC 10-01.
Two ClickHouse proxy 503s (`error trying to reach service: EOF`) were retried once each and succeeded.

---

## Conditions during the windows

| Condition | Window D (09-30) | Window T (trailing) | Source |
|---|---|---|---|
| candles_1m re-seed (seed_version 3) | **ran 00:02:33 -> 14:39:40 UTC**: 248 `INSERT INTO candles_1m_backfill_null SELECT` days done, 248 `DROP PARTITION` on candles_1m (17/h until 14:00); finished at 14:39:40 | 1 more re-seed day at **10-01 05:12:42** (1 DROP PARTITION 05:11:50; ledger last_done_at 05:12:42); otherwise none | C1 |
| Lightweight DELETEs (candles_1s + candles_1m, in pairs) | **0/h until 14:00, then 22-28/h** (111 + 111 = 222 total; p50 7.7 s on 1m, 5.0 s on 1s) | 264 + 264 = **528**; rate **rose to 42-48/h from 05:00 UTC 10-01** | 10, 10b |
| ALTER UPDATE (txs_undecodable redrive claim) | 5,999 (220-284/h all 24 h) | 5,727 (172-284/h) | 10 |
| Trades live-lane insert cadence | p50 gap 5.00 s in every 6 h bucket, p99 5.09-5.22 s; max gap 19.6 s at **14:06:53-14:07:12** (indexer rollout) | same, plus a **582.8 s gap 10-01 04:58:29 -> 05:08:12** (indexer rollout; no live trades insert for 9 min 43 s) | C2 |
| st-indexerd (prod) pod starts | **09-30 14:04:29** (pod `…69ccc66f8-rjwxs`) | **10-01 05:05:30** (pod `…64fb6747d6-g6vmx`); on boot it re-ran its schema ALTER ladder at 05:08:17-19 (19 ALTERs on trades, **10 `MODIFY QUERY` on candles_1s_mv**, ~40 on other tables) | C3, 10 |
| Container restarts (2 d) | clickhouse-0 0; prod st-indexerd 0 (all changes were rollouts, not crashes) | same | C3 |
| ClickHouse pod | up since 2026-08-26 07:02:16 UTC, no restart | same | C3 |
| Code 164 (READONLY) storm | ran until 14:06:42 (ClickHouseErrorMetric_READONLY +5,080 in D) | +1,828 (only the 09:00-14:06 overlap) | X3 |

Window D is therefore **not a steady-state day**: its first 14.6 h carry the last of the re-seed (DROP PARTITION + INSERT SELECT) and the Code-164 walker storm; its last 10 h carry the lightweight-DELETE regime. Window T has no re-seed (except one day at 05:12), has the full lightweight-DELETE regime at a rising rate, and contains one 9.7-minute ingest gap.

---

## 1-4. SELECT volume, read amplification, latency, kills (all users)

| | D finished | D killed | T finished | T killed |
|---|---|---|---|---|
| queries | 1,490,189 | 2,909 | 1,487,970 | 2,875 |
| read rows | 483.90 G | 123.46 G | 596.71 G | 123.15 G |
| **read bytes** | **44.88 TB** | **15.53 TB** | 55.88 TB | 15.26 TB |
| result rows | 52,739,346 | 0 | 93,440,226 | 0 |
| **rows read / row returned** | **9,175** | — | 6,386 | — |
| **p50 / p95 / p99 ms** | **6 / 63 / 786** | 15,001 / 60,025 / 60,104 | 7 / 80 / 917 | 15,001 / 60,024 / 60,088 |
| **Code 159** | 0 | **2,829** | 0 | 2,795 |

D total SELECT bytes 60.41 TB, killed 25.7 %. T total 71.14 TB, killed 21.5 %. Including killed reads: rows read per row returned D 11,516, T 7,704. Timestamps 08:56:38 (D), 08:56:45 (T).

Note on metric 2: the ratio moves with the denominator. Result rows fell from 144.7 M (09-29 19:28 -> 09-30 19:28) to 52.7 M (D) while rows read stayed ~0.5 T; the bulk-export families (non-mint `pulse.trades` reads, 71 M result rows on 09-30 per the verification) dominate the denominator. Read the metric next to "rows read" and per-family rows/call (5-7), not alone.

## 5. Counter family (pulse.trades, `toUInt64(count()) AS tx_count`)

| hash | user | D calls | D killed | D rows/call | D rows p50 | D TB | D p95 ms | T calls | T rows/call |
|---|---|---|---|---|---|---|---|---|---|
| 1980060604353290175 | trenchers | 19,877 | 2,633 (13.2 %) | **8,774,332** | 73,548 | 22.46 | 15,004 | 18,267 | 8,796,045 |
| 4431972729542195367 | trenchers | 172 | 1 | 19,751,901 | 17,025,616 | 0.22 | 3,478 | 157 | 19,410,961 |
| 16918429976160281253 | trenchers | 14 | 0 | 14,245 | 184 | 0 | 21 | 13 | 12,987 |
| 4401459804659144601 | trenchers | 1 | 0 | 14,342,335 | — | 0 | 529 | 1 | 14,342,335 |
| 9599371870107165099 | — | 0 | | | | | | 0 | |

All variants, call-weighted: **D 20,064 calls, 8.86 M rows/call**; T 18,438 calls, 8.88 M rows/call. The p50 (73.5 k) vs mean (8.8 M) gap: the mean is carried by hot mints. 9599371870107165099 did not run in either window. Timestamps 08:56:52 (D), 08:57:00 (T).

## 6. Point-lookup tables (user trenchers)

| table | shape | D calls | D rows/call | D rows p50 / p95 | D result rows/call | T calls | T rows/call |
|---|---|---|---|---|---|---|---|
| coverage | LIMIT 1 (2 families) | 239,733 | 55,388 | 57,344 / 57,411 | 0.18 | 219,360 | 49,341 |
| coverage | other (1 family) | 7,062 | 55,244 | 57,344 / 57,439 | 1 | 8,030 | 49,175 |
| creates | LIMIT 1 (4 families) | 162,071 | 79,795 | 73,023 / 82,667 | 0.16 | 153,702 | 76,808 |
| creates | other (42 families, incl. list scans) | 28,306 | 1,080,278 | 78,821 / 4,183,784 | 295.73 | 26,684 | 743,017 |
| graduations | point (5 families, no LIMIT 1) | 169,868 | 36,161 | 36,289 / 39,112 | 1.02 | 171,016 | 38,190 |
| holder_book_meta | LIMIT 1 (2 families) | 131,270 | 62,332 | 46,819 / 50,143 | 1.26 | 130,304 | 65,182 |
| holder_book_meta | other (3 families) | 32,180 | 82,946 | 79,727 / 172,107 | 0.02 | 31,758 | 87,024 |
| mint_daily | point (7 families, no LIMIT 1) | 148,478 | 185,020 | 161,001 / 170,192 | 2.14 | 150,970 | 200,586 |

Point shapes (LIMIT 1 + graduations + mint_daily): **D 851,420 calls, 36-185 k rows/call** (coverage 55 k, creates 80 k, holder_book_meta 62 k, graduations 36 k, mint_daily 185 k). Timestamps 08:57:09 (D), 08:57:17 (T).

## 7. Chart reads by resolution (user trenchers)

| rung | interval | D calls | D rows/call | D rows p50 / p95 | D result rows/call | D p95 ms | T calls | T rows/call |
|---|---|---|---|---|---|---|---|---|
| candles_1s | 1 SECOND | 36,344 | **21,222** | 19,845 / 27,565 | 37 | 27 | 46,760 | 14,997 |
| candles_1s | 5 SECOND | 1,825 | 32,146 | 14,058 / 110,152 | 51 | 27 | 1,540 | 30,912 |
| candles_1s | 15 SECOND | 1,009 | 29,872 | 24,878 / 65,536 | 243 | 56 | 757 | 29,827 |
| candles_1s | (none) | 485 | 519,574 | 422,647 / 1,234,136 | 29 | 39 | 849 | 477,618 |
| candles_1m | 1 MINUTE | 2,716 | **46,140** | 57,383 / 85,959 | 44 | 90 | 3,193 | 52,050 |
| candles_1m | 5 MINUTE | 669 | 83,000 | 17,043 / 246,212 | 78 | 73 | 425 | 109,006 |
| candles_1m | 15 MINUTE | 265 | 154,429 | 57,281 / 514,539 | 12 | 112 | 65 | 477,002 |
| candles_1m | 30 MINUTE | 346 | 644,866 | 703,136 / 728,055 | 92 | 203 | 405 | 591,437 |
| candles_1m | **1 HOUR** | 4,762 | **687,526** | 712,837 / 745,543 | 27 | 97 | 4,526 | 711,981 |
| candles_1m | 6 HOUR | 35 | 490,531 | 687,079 / 703,463 | 9 | 141 | 35 | 490,531 |
| candles_1m | **1 DAY** | 297 | **666,292** | 700,627 / 730,349 | 6 | 851 | 207 | 658,741 |
| candles_1m | (none) | 699 | 84,431 | 67,721 / 171,308 | 1,605 | 20 | 1,210 | 115,326 |

0 killed in any chart shape. Timestamps 08:57:23 (D), 08:57:33 (T, after one 503 retry).

## 8-9. Parts and merges (part_log, database pulse)

| | D | T |
|---|---|---|
| **NewPart** | **358,558** | 352,145 |
| MergeParts | 154,856 | 149,879 |
| **merge write** | **184.5 GB** | 177.2 GB |
| inserted (NewPart bytes) | 15.01 GB | 15.97 GB |
| MutatePart | 236,209 | 355,901 |
| MutatePart nominal bytes | 2,165.6 GB | 5,087.7 GB |
| part_log errors | 1 | 0 |

MutatePart bytes are the size of the resulting parts; lightweight-DELETE mutations hard-link untouched columns, so this is not physical write volume, but it grows with the DELETE rate (D: 10 h of deletes; T: 20 h at a rising rate). D per table (08:57:45): candles_1m 20,562 new / 70,105 mutate (567.4 GB nominal); candles_1s 20,046 / 18,572 (1,560.5 GB); mint_price_summary 20,015 new / 11.3 GB merged; trades 19,935 / 26.2 GB; trader_pnl_daily 19,904 / 7.0; mint_daily 19,904 / 3.9; transfers 18,033 / 5.7; trades_unpriced 17,993 / 11.0; quote_price_log 17,896 / 13.7; holder_book_meta 17,893 / 14.6; token_card 17,824 / 6.7; holder_state 17,566 / 10.3; pools 17,439 / 4.0; slot_expected 17,273 / 14.8; watermark 17,202 / 0.0; creates 17,018 / 10.7; cohorts 12,270; fee_claims 9,544; coverage 7,122; wallet_links 5,852; graduations 4,789; exec_fee_inflated 4,391; shed_ranges 4,311; dex_checked 3,310; holder_snapshots 2,061. Timestamps 08:57:39 (D), 08:57:55 (T, after one 503 retry).

## 10. Mutations and deletes

| kind | table | D | T |
|---|---|---|---|
| ALTER UPDATE | txs_undecodable | **5,999** (24 h active, p50 49 ms) | 5,727 |
| lightweight DELETE | candles_1m | **111** (10 h active, p50 7.7 s) | 264 (20 h, p50 6.7 s) |
| lightweight DELETE | candles_1s | **111** (p50 5.0 s) | 264 (p50 4.8 s) |
| DROP PARTITION | candles_1m | 248 (re-seed) | 96 (95 re-seed tail before 14:39 + 1 at 05:11) |
| other ALTER | various | 1 (backfill_ledger) | ~80 at 05:08 (indexer boot schema ladder) |

Scoreboard: **D 5,999 mutations + 222 lightweight deletes**; T 5,727 + 528. Timestamps 08:58:02 (D), 09:02:21 (T); hourly table 08:58:07.

## 11. Azure Blob reads from SELECTs (all users)

| | D finished | D killed | T finished | T killed |
|---|---|---|---|---|
| calls touching Blob | 13,863 | 1,721 | 16,247 | 1,733 |
| AzureGetObject | 242,458 | 830,238 | 248,163 | 814,325 |
| ReadBufferFromAzureBytes | 307.2 GB | 2,001.0 GB | 389.5 GB | 2,063.8 GB |
| request errors | 0 | 0 | 0 | 0 |

**D: 1,072,696 GETs, 2,308 GB; killed share 77.4 % of GETs, 86.7 % of bytes.** T: 1,062,488 GETs, 2,453 GB; killed 76.6 % / 84.1 %. Timestamps 08:58:15 (D), 08:58:21 (T).

## 12. Disk busy, sdb on aks-chpoole4-36914366-vmss000000 (10.224.1.38:9100)

| | avg | p95 |
|---|---|---|
| **D** (`@ 1790812800`) | **57.9 %** (0.5788) | **82.2 %** (0.8215) |
| T | 67.2 % (0.6723) | 87.5 % (0.8748) |

Timestamps 08:59:44 / 09:00:10 UTC (prom atUnix 1790845206, 1790845210). The CH node was confirmed by `node_uname_info` join (other sdb devices on the cluster are 0.1-17.6 %).

## 13. pulse.trades on disk (point in time, 08:58:30 UTC)

| disk | parts | partitions | rows | GiB | B/row |
|---|---|---|---|---|---|
| default (P20) | 307 | 57 | 905,251,435 | 148.25 | 175.8 |
| blob | 1,365 | 451 | 869,967,521 | 138.44 | 170.9 |
| **total** | **1,672** | 508 | **1,775,218,956** | **286.69** | **173.4** |

## 14. Rows dropped by the writer, 7 d (Prometheus, 09:00:18-09:01:21 UTC)

Series: `st_indexer_ch_rows_total{outcome=...}` (labels `namespace`, `table`, `outcome`).

| namespace | table | outcome | 7 d increase |
|---|---|---|---|
| **trenchers (prod)** | trades | dropped / send_dropped / enqueue_dropped / dropped_catchup | **0** (daily increases 0 on every day 09-21..10-01) |
| trenchers | trades | dropped_catchup_too_old | 28 |
| trenchers | trades | heal_enqueue_refused | 18,114 |
| trenchers | watermark | lossy_confirmed | 28 |
| trenchers | shed_ranges | redrive_abandoned | 20 |
| **staging** | trades | dropped | **5,699,419** |
| **staging** | trades_unpriced | dropped | 708,929 |

**Prod writer drops over 7 d = 28 rows** (`dropped_catchup_too_old`). The 2026-09-30 baseline "5.70 M rows dropped / 7 d" is the **staging** indexer: same metric, `namespace="staging"`, same value (5.70 M trades + 709 k trades_unpriced, as in the review's infra.md §4). Likewise `st_indexer_ch_flush_errors_total` 7 d: prod 0, staging 14,781 (the review's 14,783). `st_indexer_ingest_queue_saturated_total` IS prod: 438,684 in 7 d, by day (24 h ending 09:01 UTC) 09-26 27,857 / 09-27 323,572 / 09-28 73,352 / 09-29 9,628 / 09-30 4,363 / 10-01 0; saturation is a full ingest queue, not a counted row drop. Prod loss paths that this counter cannot see (channel abandoned on stop, F-162; uncounted `try_send` sites, F-156) remain unmeasured.

## 15. Forked rows visible, partition 20260930 (08:59:02 UTC, 10.2 s)

**270 signatures landed in 2 slots** (567 rows across 540 slot-signature pairs; max 2 slots per signature; slot gap 1-73). That is 270 phantom copies visible to any reader without a fork filter (09-30 baseline: 79-131/day, measured on earlier days; 09-30 is ~2-3x higher).

## 16. Duplicate keys, partition 20260930 (08:58:54 UTC, 3.8 s, no FINAL)

rows 20,455,042; distinct (signature, event_index) 20,454,771 → **271 duplicate rows**; distinct (slot, signature, event_index) 20,455,042 → **0 exact duplicates** (insert dedup + merges hold). All 271 duplicates are the fork re-lands of metric 15 (one per forked signature, +1 for a two-event signature).

## 17. Rollup answers refused (`st_indexer_rollup_answer_total`, namespace trenchers)

| reason | D (`@ 1790812800`) | T 24 h | 7 d |
|---|---|---|---|
| ok | 103,942 | 107,434 | 731,432 |
| gate_closed | 42,960 | 41,659 | 317,096 |
| zero_flag_off | 40,174 | 37,342 | 198,284 |
| zero_unanchored | 120 | 215 | 1,812 |
| query_error | 0 | 2 | 13 |
| **refused share** | **44.5 %** (83,254 / 187,196) | 42.4 % | 41.4 % |

Staging also exports this series (gate_closed 50 / 24 h); always filter `namespace="trenchers"`. Timestamps 09:01:31, 09:01:37 UTC.

## 18. Backup age (09:01:41 UTC)

`clickhouse_backup_last_create_remote_finish or clickhouse_backup_last_backup_end or up{endpoint="backup-metrics"}` → **no series** (no backup sidecar, no backup ever; P1 in progress).

## Extras

| | value | when |
|---|---|---|
| active parts (server / pulse) | 5,318 / 5,165 | 08:58:34 |
| MaxPartCountForPartition | **330** = `transfers` partition 20260825 (Blob, 1.39 GB); next transfers 20260827 297, trades 20260731 293 (Blob), trades 20260810 107, trades 20260816 86 | 08:58:37 |
| MemoryTracking peak | 9.73 GB (D) / 9.73 GB (T) of the 20.0 GB cap = 49 % | 09:01:41 |
| TIMEOUT_EXCEEDED increase | 2,830 (D) / 2,794 (T) | 09:01:47 |
| READONLY increase | 5,080 (D) / 1,828 (T) | 09:01:47 |
| CANNOT_PARSE_INPUT_ASSERTION_FAILED increase | 744 (D) / 289 (T) | 09:01:47 |

The most-fragmented partitions are Blob-resident August days of `transfers` and `trades` (the Blob dust the review described); they are not on the hot insert path. Whether merges on them are blocked by policy or just not scheduled is not measured here (Stage O).

## Observations (not scoreboard metrics; not verified defects)

- At indexer boot (10-01 05:08:17) the schema ladder issued **10 `ALTER TABLE pulse.candles_1s_mv MODIFY QUERY` statements in sequence**, each with a different historical SELECT (`argMinState(price_sol, ord)` → `argMinIfState(price_sol, ord, NOT is_dust)` → `argMinIfState(open_price, ord, ohlc_eligible)` ...). Whether a trades insert can land between two of them and fold under an older formula is not measured (the live lane was paused 04:58-05:08, so probably not on this boot). Candidate for Stage C / W.
- The 9.7-minute live-lane gap at the 05:05 rollout (no live trades insert 04:58:29 -> 05:08:12) is far larger than the 19.6 s gap at the 09-30 14:04 rollout.
