# Lane D: candle correctness and completeness (prod ClickHouse, 2026-10-19)

Raw queries and outputs: `D-correctness.txt` (same folder). Every data read ran after `EXPLAIN ESTIMATE` under 20 M rows, `--readonly 1`, `max_execution_time=60`, `max_memory_usage=4e9`, one query at a time.
Regression SQL: `D-reg-trades-vs-candles-1m.sql` (summary) and `D-reg-trades-vs-candles-1m-detail.sql` (per minute).

Labels: MEASURED (prod data), CONFIRMED-CODE (code at `97913ebbf` or live MV text), INFERRED, ESTIMATE, UNKNOWN.

## Headline

| # | Finding | Label | Size |
|---|---|---|---|
| D1 | **10-10 candles are missing for 1,429 mints for the whole day.** The candle repair deleted them, then the re-insert hit the 3.73 GiB query memory limit 5 times and the queue gave up (`state=failed`). No restore runs after that. | MEASURED + CONFIRMED-CODE | 5.26 M of 18.54 M trades (28.4 %) missing from `candles_1s`, `candles_1m` and `candles_usd_1s` on 10-10. 841 of 841 mints with no candles (06-07h sample) are in the failed queue; 0 mints outside it are missing. |
| D2 | **Live inserts can land in `pulse.trades` without reaching the candle MVs.** 10-16 (CH OOM day): 4 minutes lost. | MEASURED; cause INFERRED | 10,626 trades (0.10 % of 10-16) in 17:56, 17:57, 19:03, 20:00. In the 20:00 case two trade inserts at 20:00:32.104 and 20:00:32.444 (block 20:00:14 to 20:00:31) have no candles at all. The USD MV lost a different set: 1,124 USD buckets missing and 6,011 with other counts than SOL. |
| D3 | **A trade row re-inserted later is counted twice by candles** (ReplacingMergeTree dedups `trades`, the AggregatingMergeTree candles sum both inserts). | MEASURED + CONFIRMED-CODE | Now: 2 trades in 7 days (e.g. `WvLyt...coin` 10-18 17:12:43, re-inserted by the 10-19 10:19 restart heal 17 h later). September: 48 k to 79 k extra trades per event (09-20 05:02 to 05:10, some minutes 3x). |
| D4 | **Rows whose `ohlc_side_pool` became 1 after folding are still in the candles.** | MEASURED; mechanism INFERRED | 10-03 to 10-09: 250 to 4,318 extra trades per 12 h, in 129 to 589 minutes of 720. Recomputing with side-pool rows included matches stored exactly. None since 10-10. Volume and counts are high; side-pool prices are also in OHLC. |
| D5 | **USD candles have no price where the trade row has `sol_usd = 0`.** | MEASURED + CONFIRMED-CODE (`eligible_u = ohlc_eligible AND rate > 0`) | 10-18: 14,042 trades with `sol_usd = 0`, all from the 17:00 catch-up after a ~14 min stall. 4,961 USD 1s buckets have trades but no price where the SOL bucket has one. |
| D6 | **For days before 09-29, `candles_1s` and `candles_1m` disagree.** The 1m rung was rebuilt with the current formula and 1s was not. | MEASURED | 09-20: 55 % of 1m buckets differ in open/close; 09-25: 62 %. Counts and volume agree. From 09-29 on: 0 mismatches. This ages out when 1s TTL (30 d) drops those days, about 10-29. |

Clean: live 1s/1m/USD fold matches raw trades exactly on 10-11 to 10-15, 10-17, 10-19; no open/close ordering ties today; F-176 (previous-slot time) is fixed; F-196 signature is gone; USD rate is the trade-time rate.

## Check table

| # | Check | Sample | Mismatches | % | Verdict |
|---|---|---|---|---|---|
| 1a | 1s SOL recompute (MV formula over `trades FINAL`) vs `candles_1s`, 18 top mints x 30 min | 10-19 15:00: 15,908 buckets | 0 | 0 | clean |
| | | 10-17 10:00: 19,501 | 0 | 0 | clean |
| | | 10-16 20:00: 23,206 | 184 missing, 10 count/vol/OHLC | 0.84 | defect D2 |
| | | 09-25 12:00: 16,937 | 5,750 open/close, 5,548 high/low; 0 count/vol | 34 | defect D6 (old formula in 1s) |
| 1b | 1s USD recompute vs `candles_usd_1s`, same windows | 10-19, 10-17 | 0 | 0 | clean |
| | | 10-16 20:00 | 184 missing, 10 mismatch | 0.84 | defect D2 |
| 1c | `candles_1m` vs 1s rolled up, same windows | 10-19, 10-17, 10-16 (396 to 432 min) | 0 | 0 | clean |
| | | 09-25 (415 min) vs raw recompute | 16 o/c, 26 h/l | 3.9 / 6.3 | 1m mostly matches current formula |
| 1d | `candles_1m` vs 1s, ALL mints, whole day | 09-29, 09-30, 10-01, 10-05, 10-15, 10-18 (0.93 to 1.13 M buckets/day) | 0 | 0 | clean |
| | | 09-20 (762 k) | 416,697 o/c; 2,425 1s-only | 54.7 | defect D6 |
| | | 09-25 (800 k) | 498,178 o/c | 62.3 | defect D6 |
| 1e | Raw trades (MV formula) vs `candles_1m` trade count, ALL mints per minute, 12 h chunks | 10-11..10-15, 10-17, 10-19 | 0 | 0 | clean |
| | | 10-16 | 4 minutes short, 10,626 trades | 0.10 | defect D2 |
| | | 10-18 | 1 minute +1 | 0.00001 | defect D3 |
| | | 10-10 | 1,440 of 1,440 minutes short, 5,261,814 trades | 28.4 | defect D1 |
| | | 10-03..10-09 | 129 to 589 min/12h over, 250 to 4,318 trades/12h | 0.002 to 0.05 | defect D4 |
| | | 09-29 PM | 360 min over, 74,035 trades | 0.71 | defect D3 history |
| | | 09-20 / 09-22 / 09-24 AM | 9 to 37 min over, 79,472 / 79,446 / 48,407 | 0.6 to 0.96 | defect D3 history |
| | | 09-20 PM, 09-22 PM, 09-24 PM, 09-27 | 0 | 0 | clean |
| 2 | Open/close ordering ties (`ord = slot*2^30 + tx_index, event_index`) | 10-19 14h, 810,195 rows | 0 unknown tx_index, 0 key collisions | 0 | clean |
| | | 09-25 12h, 564,032 rows | 100 % tx_index unknown, ord falls back to `cityHash64(signature)` | 100 | inconclusive: deterministic but not chain order inside a slot before slot 451,719,008 (CONFIRMED-CODE in MV) |
| 3a | Unmerged duplicate trade keys | 10-18 12-24h: 10,100,992 raw vs 10,100,991 FINAL | 1 | 0.00001 | clean (but see D3) |
| 3b | Ingest lag `ingest_time - block_time` | see table below | | | defect: late rows exist (corrections) |
| 4 | `complete_to` lag | n/a | n/a | n/a | UNKNOWN: in memory only, exported as `st_indexer_candle_complete_to_lag_seconds` (Prometheus not allowed). Proxy in 3b. |
| 5a | Global 1-minute dips (trades < 50 % of 31-min median), 10-12..10-19 | 11,070 minutes | 0 | 0 | clean |
| 5b | 10-19 open `restart_gap` 458797489..458797574 | 86 slots | rows landed (3,670 vs 4,487 / 4,142 neighbours); PumpSwap 1,596 vs 1,705 / 1,536; other venues ~27 % lower | | ledger stale (row still `open` though healed); other-venue shortfall inconclusive |
| 6a | Trade `sol_usd` vs per-minute median of `quote_price_log.sol_usd` | 10-19 14h, 810,195 rows | 0 zero; p50 0 %, p99 0.33 %, max 0.56 % | 0 | clean (trade-time rate, not current) |
| 6b | USD buckets vs SOL buckets, all mints per day | 10-07 (7.88 M), 10-10 (4.36 M) | 0 | 0 | clean |
| | | 10-16 (6.71 M) | 1,124 missing, 6,011 count diff, 758 unpriced | 0.017 / 0.09 | defect D2 |
| | | 10-18 (6.55 M) | 4,961 unpriced | 0.076 | defect D5 |
| 7a | 1s wick vs neighbours, top 100 mints, 24 h | 1,323,907 bars | 0 dips > 50 %, 1 spike > 2x | 0.0001 | clean |
| 7b | F-196 signature (PumpSwap row V=0 between V>0 rows, same pool) | 10-19 13-15h, 476,061 PumpSwap rows | 0 | 0 | clean (F-196 no longer seen) |
| 7c | Same-pool `post_price(i)` vs `pre_price(i+1)` jump > 10 % | same 2 h, ~688 k pairs | 77 (> 2x: 9 DAMM v2, 2 CPMM) | 0.011 | inconclusive (can be legit) |
| 7d | 1m bars whose low < 50 % of min(open, close), all mints, 24 h | 971,669 bars | 4,106 (3,124 mints) | 0.42 | inconclusive: the one sampled (`B2GSNnhe...` 03:51) is a real collapse, pre/post chain consistent |
| 8 | F-176: two-lane slots where non-PumpSwap rows are 1 s earlier | 10-19 14h: 16,627 slots; 10-12 12h: 16,431 | 0 / 0 | 0 | clean (fixed) |

### Ingest lag (check 3b, MEASURED, raw rows)

| Day | Rows | p50 s | p90 s | p99 s | p99.9 s | > 10 s | > 60 s | > 10 min | > 1 h |
|---|---|---|---|---|---|---|---|---|---|
| 10-19 (0-16h) | 12,382,281 | 3.56 | 5.62 | 6.42 | 6.9 | 4,646 | 732 | 38 | 14 |
| 10-18 | 18,494,126 | 3.56 | 5.70 | 6.56 | 565.1 | 123,861 | 114,721 | 27,067 | 3,785 |
| 10-16 | 19,104,431 | 3.58 | 5.68 | 7.25 | 46.2 | 223,073 | 30,981 | 4,447 | 1,714 |
| 10-10 | 18,548,603 | 3.60 | 5.72 | 6.45 | 25.5 | 30,143 | 11,433 | 10,942 | 10,889 |

10-18: 110,846 rows of block hour 17:00 landed 67 to 850 s late (a stall and catch-up); ~3 k rows of 15:00 landed 14-15 h later (heal). Any bar the chart marked final before those rows landed was wrong until the revision path corrected it (INFERRED from `complete_to.rs` design).

### Open `ingest_breaks` now (MEASURED)

| kind | open rows | note |
|---|---|---|
| slot_missing_rows | 141,760 (expected 9.10 M, landed 8.88 M) | newest detected 09-29 17:55; nothing new since |
| phantom_finalized | 8,679 | through 10-19 05:08 |
| recount_delta | 4,514 | through 10-19 05:08 |
| pg_pulse_parity | 41 | through 10-18 |
| candle_fold_parity | 16 | through 10-17 |
| deploy_discard | 2 | 10-11: 2,692 txs discarded |
| restart_gap, gap_queue, expected_lost | 1 each | restart_gap 10-19 already healed |

`gap_queue_scan` resolved row has slots = -441,617,871 (slot_to < slot_from), a ledger bug. `candle_day_trust` and `candles_1m_backfill_ledger` end 09-27.

## Regression SQL

D1 (repair left a day without candles). Cheap; run per day:
```sql
SELECT q.day, count() failed, countIf(c.mint = '') without_candles
FROM (SELECT day, mint FROM pulse.candle_repair_queue FINAL WHERE state = 'failed' AND day = 20261010) q
LEFT JOIN (SELECT DISTINCT mint FROM pulse.candles_1m WHERE toYYYYMMDD(ts) = 20261010) c ON q.mint = c.mint
GROUP BY q.day
```
Expected 0 `without_candles`. Today: 1,429 failed, all 1,429 without candles on 10-10 (the 06h sample showed 841 of 841).

D2, D3, D4 (raw trades vs candles per minute, all mints): `D-reg-trades-vs-candles-1m.sql`. It is the live `candles_1s_mv` SELECT with its source swapped to `pulse.trades FINAL WHERE toYYYYMMDD(block_time)=D AND slot BETWEEN s0 AND s1 AND block_time in [w0,w1)`, summed per minute and FULL JOINed to `sum(trades)` of `candles_1m`. Expected `minutes_short = minutes_over = 0`. Take slot bounds from `pulse.slot_expected` per 12 h (`quantileExact(0.02/0.98)(slot)` ± 8,000); the slot rate changed on 10-09 from ~13.4 k to ~16.6 k per hour, so do not extrapolate.

D5 (USD unpriced):
```sql
SELECT toStartOfHour(block_time) h, count() zero_rate_rows
FROM pulse.trades
WHERE toYYYYMMDD(block_time) = 20261018 AND slot BETWEEN 458223474 AND 458630047
  AND sol_usd = 0 AND is_wash_dust = 0 AND ohlc_side_pool = 0
GROUP BY h
```
Expected 0 rows.

D2 / D5 (USD rung parity with SOL rung), per day:
```sql
SELECT count() sol_buckets, countIf(u.t = 0) usd_missing, countIf(u.t > 0 AND u.t != s.t) cnt_mm,
       countIf(s.h > 0 AND u.t > 0 AND u.h = 0) usd_unpriced
FROM (SELECT mint, ts, sum(trades) t, max(high) h FROM pulse.candles_1s WHERE toYYYYMMDD(ts) = 20261016 GROUP BY mint, ts) s
LEFT JOIN (SELECT mint, ts, sum(trades) t, max(high) h FROM pulse.candles_usd_1s WHERE toYYYYMMDD(ts) = 20261016 GROUP BY mint, ts) u
  ON s.mint = u.mint AND s.ts = u.ts
```
Expected all 0 (day must be on or after 10-06).

D6 (1m vs 1s rung parity), per day:
```sql
SELECT count() b, countIf(b.t = 0) only_1m, countIf(a.t = 0) only_1s,
       countIf(a.t > 0 AND b.t > 0 AND a.t != b.t) cnt_mm,
       countIf(a.t > 0 AND b.t > 0 AND (abs(a.o-b.o) > 1e-9*abs(a.o) OR abs(a.c-b.c) > 1e-9*abs(a.c))) oc_mm
FROM (SELECT mint, ts, argMinMerge(open) o, argMaxMerge(close) c, sum(trades) t FROM pulse.candles_1m WHERE toYYYYMMDD(ts) = 20260925 GROUP BY mint, ts) a
FULL OUTER JOIN (SELECT mint, toStartOfMinute(ts) AS m, argMinMerge(open) o, argMaxMerge(close) c, sum(trades) t FROM pulse.candles_1s WHERE toYYYYMMDD(ts) = 20260925 GROUP BY mint, m) b
  ON a.mint = b.mint AND a.ts = b.m
```
Expected all 0.

## Code facts used (CONFIRMED-CODE)

* Candle tables are AggregatingMergeTree with `argMin/argMax` states keyed by `ord` and summed counts; `trades` is ReplacingMergeTree(block_time) on `(slot, signature, event_index)`. The MVs fold each insert block, so a re-inserted key is counted again and a later-changed flag is never retracted (D3, D4).
* `candles_usd_1s_mv` prices with the row's own `sol_usd` (`price_sol * rate`), only for `block_time >= 2026-10-06`; `eligible_u` needs `rate > 0` (D5).
* `candle_repair.rs` `delete()` then `reinsert()` as separate statements; `MAX_ATTEMPTS = 5`, then `QueueState::Failed`; the comment says keys "stay queued, so the next attempt rebuilds them whole", but `failed` is terminal (D1).
* `complete_to` lives in process memory (`terminal/complete_to.rs`); nothing in ClickHouse records it. `ANCHOR_CAP = 8_192` slots is documented as "~55 minutes at 400 ms"; at the measured ~4.6 slots/s it is ~30 min (INFERRED).

## Not measured, and why

* `complete_to` lag now and over 24 h: only in Prometheus / the HTTP response; this lane may use ClickHouse only. UNKNOWN.
* Cause of D2 (why the MV insert was lost while the `trades` insert stayed): needs writer logs or `system.query_log` around 10-16 17:56, 19:03, 20:00. INFERRED: a CH memory error during the MV push, then a retried block deduplicated in `trades`, so the MV never re-ran.
* Whether D4 side-pool rows changed OHLC (not only counts) on 10-03..10-09: not run.
* Slot to chain block time against RPC: no external calls. F-176 checked only by the two-lane test.
* 10-06 USD parity: the estimate was over 20 M rows, so it was skipped.
* Days before 09-20 and after the 1s TTL: not sampled.
