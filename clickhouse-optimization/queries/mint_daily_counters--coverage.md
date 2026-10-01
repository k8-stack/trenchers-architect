# Q · `mint_daily_coverage` (future shape id `mint_daily_counters`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **GRANULARITY**: point-lookup table rebuild) · **Catalogue rank:** 13 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The rollup's answer to the coverage question (min/max slot, trade count) for one mint.
- **Hashes:** 16343612425245415784
- **Caller:** st-indexer `mint_daily.rs:262-275` `coverage_sql_with_guard` via `coverage_with_deadline` (`fetch_one`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** trade_backfill coverage sweep 30 s (≤ 128 probes) and `ch_bounds` floors.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep (this is the rollup working); fix the table's granularity.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toUInt64(min(min_slot)) AS min_slot, toUInt64(max(max_slot)) AS max_slot, toUInt64(sum(trades)) AS cnt FROM pulse.mint_daily WHERE mint = ? SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.mint_daily |
| calls/day | 92,634 |
| rows read / call | 160,004 |
| rows read / day | 14.82 G |
| bytes read / day | 799.9 GB (1.32 % of all SELECT bytes) |
| bytes read / call | 8.6 MB |
| result rows / call | 1 |
| rows read per row returned | 160,016 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 15 / 29 / 56 ms |
| kills / exceptions | 7 Code 159 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 8d6855c4…, read 160,014 rows, 1 result row; mint 24Nu…VUfVi.
- Plan: MinMax/Partition condition true, 46/46 parts, 852 granules → PrimaryKey(mint) **38/46 parts, 38/852 granules** (one granule of 8,192 in each part the mint appears in).

## 3. Best possible

- **Verdict: GRANULARITY.** EXPLAIN 38 of 46 parts × 1 granule (8,192) = up to 311 k (measured 160 k). At granularity 1,024 and ≤ 3 parts per month partition: a 1-2-month mint reads 1-6 granules ≈ 1-6 k.
- **Expected rows/call after:** 3.0 k (today 160.0 k); expected bytes/day after ≈ 15.0 GB (rows/call × 92,634 calls × today's 54 B/row) vs 799.9 GB today.
- **Blocking unit:** T#6 point tables (mint_daily 1,024 + forced merge).
- **Alternatives considered:** CACHE: the indexer's in-RAM card has the counters but not the history floor; keep the rollup read and make it cheap.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 92,634 | | S6 |
| rows/call | 160,004 | | S6 |
| GB/day | 799.9 | | S6 |
| p95 ms | 29 | | S6 |
| Code 159/day | 7 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
