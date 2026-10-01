# Q · `mint_daily_counters` (future shape id `mint_daily_counters`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **GRANULARITY**: point-lookup table rebuild) · **Catalogue rank:** 19 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The rollup's counters for one mint (the answer counters_rebuild replaces when the gate is closed).
- **Hashes:** 13466350975193384584
- **Caller:** st-indexer `mint_daily.rs:348-360` `counters_sql` (`fetch_one`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** every counter rebuild the gate admits (rebuild_counters, gap_heal 10/30 s, coverage lane).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep; fix the table's granularity.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toUInt64(sum(trades)) AS tx_count, toUInt64(sum(buys)) AS buy_count, toUInt64(sum(sells)) AS sell_count, toUInt64(sum(vol_lamports)) AS vol_lamports, toUInt64(sum(fees_lamports)) AS fees_lamports, toUInt64(max(max_slot)) AS max_slot FROM pulse.mint_daily WHERE mint = ? SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.mint_daily |
| calls/day | 42,940 |
| rows read / call | 159,567 |
| rows read / day | 6.85 G |
| bytes read / day | 393.2 GB (0.65 % of all SELECT bytes) |
| bytes read / call | 9.2 MB |
| result rows / call | 1 |
| rows read per row returned | 159,567 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 15 / 41 / 73 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 2caf172f…, read 159,566 rows, 1 result row; mint 5JFm…spump.
- Plan: MinMax/Partition condition true, 51/51 parts, 857 granules → PrimaryKey(mint) **47/51 parts, 47/857 granules**.

## 3. Best possible

- **Verdict: GRANULARITY.** Same plan as mint_daily_coverage (38 parts × 8,192): ≤ 1-6 k rows at 1,024 after forced merge.
- **Expected rows/call after:** 3.0 k (today 159.6 k); expected bytes/day after ≈ 7.4 GB (rows/call × 42,940 calls × today's 57 B/row) vs 393.2 GB today.
- **Blocking unit:** T#6 point tables.
- **Alternatives considered:** CACHE: the counters are in the indexer's RAM card; this read exists to (re)build that card, so it stays a read.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 42,940 | | S6 |
| rows/call | 159,567 | | S6 |
| GB/day | 393.2 | | S6 |
| p95 ms | 41 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
