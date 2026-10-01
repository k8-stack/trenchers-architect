# Q · `creates_genesis` (future shape id `creates_lookup`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **CACHE**: serve from memory) · **Catalogue rank:** 17 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The create (genesis) block time and slot of a mint for the cohort sweep.
- **Hashes:** 4606877484984550836
- **Caller:** st-indexer `cohort_backfill.rs:3194-3197` `genesis_sql` (`genesis_lookup`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** cohort sweep 30 s (budget 40 + anchors); 139 k calls/day, 92.3 % return no row.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Move the hot answer into the registry (create slot already carried); keep ClickHouse for misses only.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toInt64(toUnixTimestamp(block_time)) AS block_time, slot FROM pulse.creates WHERE mint = ? LIMIT ? SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.creates |
| calls/day | 139,290 |
| rows read / call | 67,783 |
| rows read / day | 9.44 G |
| bytes read / day | 500.7 GB (0.83 % of all SELECT bytes) |
| bytes read / call | 3.6 MB |
| result rows / call | 0.08 |
| rows read per row returned | 882,302 |
| calls returning no row | 92.3 % |
| p50 / p95 / p99 | 5 / 11 / 21 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id e992af46…, read 67,783 rows, 0 result rows; mint CxpG…tZ18.
- Plan: PrimaryKey(mint) **13/14 parts, 13/528 granules**.

## 3. Best possible

- **Verdict: CACHE.** Point read reads 13 parts × 1 granule (EXPLAIN 13/528, 67.8 k rows) for 0.08 rows. The indexer writes creates and its registry carries the create slot; 92 % misses are mints with no create row → a negative set removes them. Fallback after T#6: ≤ 3 × 512 = 1.5 k.
- **Expected rows/call after:** 0 (today 67.8 k); expected bytes/day after ≈ 0.0 GB (rows/call × 139,290 calls × today's 53 B/row) vs 500.7 GB today.
- **Blocking unit:** Q-C1 (registry create slot + negative cache; owner: st-indexer creates writer).
- **Alternatives considered:** GRANULARITY alone: 67.8 k → ≤ 1.5 k rows at 139 k calls/day (0.2 G rows/day); the negative cache removes 92 % of the calls.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 139,290 | | S6 |
| rows/call | 67,783 | | S6 |
| GB/day | 500.7 | | S6 |
| p95 ms | 11 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
