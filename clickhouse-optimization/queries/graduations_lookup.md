# Q · `graduations_lookup` (future shape id `graduations_lookup`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **CACHE**: serve from memory) · **Catalogue rank:** 21 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Graduation time / slot of a mint for the cohort sweep (two statements, one per field).
- **Hashes:** 18301733352434587862 (min block_time), 13957654366702969828 (min slot)
- **Caller:** st-indexer `cohort_backfill.rs:4266` / `:4276-4280` (`graduation_slot_from_ch`, `graduation_from_ch`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** cohort sweep 30 s; 168 k calls/day for a 337 k-row table.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Serve from the registry token card (`graduated_at`); merge the two statements for the remaining misses.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT toInt64(toUnixTimestamp(min(block_time))) AS block_time FROM pulse.graduations WHERE mint = ? SETTINGS …   |   SELECT min(slot) AS slot FROM pulse.graduations WHERE mint = ? SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.graduations |
| calls/day | 168,322 |
| rows read / call | 35,878 |
| rows read / day | 6.04 G |
| bytes read / day | 320.2 GB (0.53 % of all SELECT bytes) |
| bytes read / call | 1.9 MB |
| result rows / call | 1 |
| rows read per row returned | 35,878 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 3 / 8 / 17 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 2 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 8dc5c3a6…, read 35,699 rows; `min(block_time) … WHERE mint = '7EvF…pump'`.
- Plan: PrimaryKey(mint) **4/4 parts, 4/43 granules**.

## 3. Best possible

- **Verdict: CACHE.** EXPLAIN 4 parts × 1 granule (35.7 k rows) for 1 aggregate row. The registry token card already carries `graduated`/`graduated_at`; two lookups per mint can be one. Fallback after T#6: ≤ 1.5 k.
- **Expected rows/call after:** 0 (today 35.9 k); expected bytes/day after ≈ 0.0 GB (rows/call × 168,322 calls × today's 53 B/row) vs 320.2 GB today.
- **Blocking unit:** Q-C1 (token card `graduated_at` in the registry; owner: st-indexer).
- **Alternatives considered:** GRANULARITY alone: 35.7 k → ≤ 1.5 k rows at 168 k calls/day.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 168,322 | | S6 |
| rows/call | 35,878 | | S6 |
| GB/day | 320.2 | | S6 |
| p95 ms | 8 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
