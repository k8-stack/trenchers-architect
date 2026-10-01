# Q · `ath_seed_raw` (future shape id `ath_seed`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **ROLLUP**: serve from a rollup) · **Catalogue rank:** 9 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** All-time-high seed: the largest sane price of a mint over raw trades in a window the `mint_price_summary` does not cover (history before 08-20), with read caps (`max_rows_to_read`/`max_bytes_to_read`, 89 cap rejections on 09-30).
- **Hashes:** 15715532394523269787, 17887440563407603605, 12665515239544762077 (≤ 09-26 10:38)
- **Caller:** st-indexer `trade_backfill.rs:3601-3618` `trades_max_price_sql_bounded` (via `seed_ath_from_history_with`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** per rebuild after a `mint_price_summary` miss ("uncovered" history before 08-20); Redis daily budget 8,000 (`trade_backfill.rs:2941`).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Move to the rollup (`mint_daily.high_price`), retire `mint_price_summary` (final doc G.5).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT maxIf((if(virtual_token_reserves > ?, virtual_sol_reserves / (virtual_token_reserves * if(venue IN (?..), ?..)), if(real_token_reserves > ?, (real_sol_reserves + virtual_sol_reserves) / real_token_reserves * pow(?, if(token_decimals = ?, …, token_decimals)) / ?..))) AS p, NOT (p >= ? AND abs(p / ? - ?) < ?)) AS max_price FROM pulse.trades WHERE mint = ? AND slot >= ? AND block_time >= toDateTime64(?..) AND block_time <= toDateTime64(?..) SETTINGS …, max_rows_to_read = ?, max_bytes_to_read = ?, read_overflow_mode = ?
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 2,112 |
| rows read / call | 9,695,837 |
| rows read / day | 20.48 G |
| bytes read / day | 1,152.1 GB (1.91 % of all SELECT bytes) |
| bytes read / call | 545.5 MB |
| result rows / call | 0.96 |
| rows read per row returned | 10,122,396 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 698 / 4087 / 7198 ms |
| kills / exceptions | 89 Code 158/307 |
| hashes active on 09-30 | 2 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 3f62a8a8…, read 9,414,513 rows; mint DG1S…pump (162 trades in the window), `slot >= 437189878 AND block_time BETWEEN 2026-08-05 AND 2026-09-02`.
- Plan: MinMax 439/1,677 parts, 74,087 granules → Partition 439/439 → PrimaryKey(slot) 439/439, 72,411 → idx_mint **85/439 parts, 1,188 granules** (9.7 M rows, August = Blob-resident parts).

## 3. Best possible

- **Verdict: ROLLUP.** Missing column: per-(mint, day) `high_price` = maxIf(price, NOT sentinel) with the same price expression; lifetime ATH = max over ≤ 13 months of `mint_daily` (≤ 6,144 rows). EXPLAIN instance: 1,188 granules / 85 Blob-era parts (9.4 M rows) for a mint with 162 trades in the window.
- **Expected rows/call after:** 6.0 k (today 9.70 M); expected bytes/day after ≈ 0.7 GB (rows/call × 2,112 calls × today's 56 B/row) vs 1,152.1 GB today.
- **Blocking unit:** Q-R1b mint_daily `high_price` column.
- **Alternatives considered:** KEY: still reads every Blob-era part of the window; `mint_price_summary` extension: rejected by the final doc (51x merge amplification, retire into `mint_daily`).

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 2,112 | | S6 |
| rows/call | 9,695,837 | | S6 |
| GB/day | 1,152.1 | | S6 |
| p95 ms | 4087 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
