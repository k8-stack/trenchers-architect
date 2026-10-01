# Q · `chart_1h` (future shape id `chart_1h`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **KEY**: waits for a Stage T key/partition change) · **Catalogue rank:** 23 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Hourly candles folded at read time from the 1-minute rung over the chart window (28 days in the instance).
- **Hashes:** 7168775833690818087
- **Caller:** st-indexer `terminal/candles.rs:664-700` MV window over `candles_1m` with `toStartOfInterval(ts, INTERVAL 1 HOUR)` (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** HTTP `GET /terminal/{mint}/candles?res=60` (and ws-server candle lane), 4.8 k/day.
- **Lane / user:** interactive (priority 1) / `trenchers`.
- **First decision:** Keep; month partitions now, a scheduled 1 h rung later (Stage C).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toInt64(toUnixTimestamp(bucket)) AS ts, argMinMerge(open) AS open, max(high) AS high, min(low) AS low, argMaxMerge(close) AS close, sum(vol_sol) AS volume_sol, sum(vol_token) AS volume_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells FROM ( SELECT toStartOfInterval(ts, INTERVAL ? HOUR) AS bucket, open, high, low, close, vol_sol, vol_token, trades, buys, sells FROM pulse.candles_1m WHERE mint = ? AND ts >= fromUnixTimestamp(?) AND ts < fromUnixTimestamp(?) ) GROUP BY bucket ORDER BY bucket ASC SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.candles_1m |
| calls/day | 4,799 |
| rows read / call | 686,108 |
| rows read / day | 3.29 G |
| bytes read / day | 224.0 GB (0.37 % of all SELECT bytes) |
| bytes read / call | 46.7 MB |
| result rows / call | 26.83 |
| rows read per row returned | 25,568 |
| calls returning no row | 6.5 % |
| p50 / p95 / p99 | 32 / 98 / 231 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 7b589ce4…, read 686,138 rows, 27 result rows; mint mogA…YQev, `ts` 2026-09-02 → 2026-09-30 (28 days).
- Plan: MinMax(ts) 141/654 parts, 3,055 granules → Partition 141/141 (28 day partitions) → PrimaryKey(mint, ts) **102/141 parts, 102/3,055 granules** (one granule per part).

## 3. Best possible

- **Verdict: KEY.** 28-day window touches 28 day partitions: EXPLAIN 102 parts × 1 granule (836 k max; 686 k measured) for 27 result rows. Month partitions: ≤ 2 partitions × ≤ 10 parts × 1 granule ≈ 80-160 k; the scheduled 1 h rung (Stage C) reads ~700 rows.
- **Expected rows/call after:** 80.0 k (today 686.1 k); expected bytes/day after ≈ 26.1 GB (rows/call × 4,799 calls × today's 68 B/row) vs 224.0 GB today.
- **Blocking unit:** T#13 candles_1m month partitions → C#18 1 h rung (< 2 k).
- **Alternatives considered:** Read 1 h from `candles_1s`: worse (60x the rows). 1 h rung via MV: rejected by the final doc (part/merge pressure); scheduled 1 h job: Stage C #18.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 4,799 | | S6 |
| rows/call | 686,108 | | S6 |
| GB/day | 224.0 | | S6 |
| p95 ms | 98 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
